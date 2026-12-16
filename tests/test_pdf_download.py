"""Tests for ingest/pdf_download.py and sql/009 (card F2-02). No real network."""

import hashlib
import random
import uuid
from collections.abc import Iterator
from pathlib import Path

import httpx
import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db import migrate as migrate_module
from dupla_entrada.ingest import pdf_download
from dupla_entrada.ingest.pdf_download import (
    HTML_GIVE_UP_AT,
    MAX_ATTEMPTS,
    backoff_seconds,
    classify_body,
    download_one,
    is_pdf,
    process_next,
    requeue_errors,
    storage_path,
    store_file,
)

GOOD_PDF = b"%PDF-1.7\n" + b"x" * 2000 + b"\n%%EOF\n"
HTML_PAGE = (
    b"\r\n\r\n<!DOCTYPE html><html><title>ENET Download de Documento</title></html>"
)
URL = "https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?numSequencia=1"


def client_for(
    *responses: httpx.Response | Exception,
) -> tuple[httpx.Client, list[int]]:
    """A client that answers with the given responses in order (the last one repeats)."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        index = min(len(calls), len(responses) - 1)
        calls.append(index)
        answer = responses[index]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def served(
    body: bytes, status: int = 200, content_type: str = "text/html; charset=utf-8"
):
    return httpx.Response(status, content=body, headers={"content-type": content_type})


def fetch(client, tmp_path):
    return download_one(
        client, URL, tmp_path / "pdfs", min_interval=0, sleep=lambda _: None
    )


# --- Pure --------------------------------------------------------------------------


def test_a_pdf_is_recognised_by_its_bytes_not_by_the_content_type():
    assert is_pdf(GOOD_PDF)
    assert not is_pdf(HTML_PAGE)
    assert not is_pdf(b"")


def test_classification_ok_suspect_and_not_pdf():
    assert classify_body(GOOD_PDF) == "ok"
    assert classify_body(b"%PDF-1.4 tiny") == "suspect"  # under 1 KB
    assert (
        classify_body(b"%PDF-1.7\n" + b"x" * 5000) == "suspect"
    )  # truncated: no %%EOF
    assert classify_body(HTML_PAGE) == "not_pdf"


def test_backoff_grows_with_the_attempt_and_is_capped():
    rng = random.Random(1)
    delays = [backoff_seconds(n, rng) for n in (1, 2, 3)]

    assert delays[0] < delays[1] < delays[2] or delays[2] > 4  # grows, jitter aside
    assert all(
        backoff_seconds(30, rng) <= 45 for _ in range(20)
    )  # cap 30 s x jitter 1.5


def test_storage_path_is_sharded_by_the_first_two_hash_characters(tmp_path):
    assert (
        storage_path(tmp_path, "ab" + "c" * 62) == tmp_path / "ab" / f"ab{'c' * 62}.pdf"
    )


def test_store_file_is_content_addressed_and_idempotent(tmp_path):
    first = store_file(tmp_path, GOOD_PDF)
    second = store_file(tmp_path, GOOD_PDF)

    assert first == second == hashlib.sha256(GOOD_PDF).hexdigest()
    assert storage_path(tmp_path, first).read_bytes() == GOOD_PDF
    assert len(list(tmp_path.rglob("*.pdf"))) == 1
    assert not list(tmp_path.rglob(".*"))  # no temp file left behind


# --- download_one (mock server) -------------------------------------------------------


def test_a_pdf_served_as_text_html_is_ok(tmp_path):
    client, _ = client_for(served(GOOD_PDF, content_type="text/html"))

    outcome = fetch(client, tmp_path)

    assert (outcome.status, outcome.attempts, outcome.size_bytes) == (
        "ok",
        1,
        len(GOOD_PDF),
    )
    assert storage_path(tmp_path / "pdfs", outcome.sha256).exists()


def test_an_html_answer_is_retried_and_the_pdf_comes_later(tmp_path):
    client, calls = client_for(served(HTML_PAGE), served(HTML_PAGE), served(GOOD_PDF))

    outcome = fetch(client, tmp_path)

    assert (outcome.status, outcome.attempts) == ("ok", 3)
    assert len(calls) == 3


def test_html_every_time_ends_as_not_pdf_with_a_snippet(tmp_path):
    client, _calls = client_for(served(HTML_PAGE))

    outcome = fetch(client, tmp_path)

    assert (outcome.status, outcome.attempts) == ("not_pdf", HTML_GIVE_UP_AT)
    assert "ENET Download" in outcome.error
    assert not (tmp_path / "pdfs").exists()  # nothing stored for a non-PDF


def test_a_404_is_final_and_not_retried(tmp_path):
    client, calls = client_for(served(b"missing", status=404))

    outcome = fetch(client, tmp_path)

    assert (outcome.status, outcome.attempts) == ("error", 1)
    assert "404" in outcome.error and len(calls) == 1


def test_cookies_are_not_kept_so_the_load_balancer_cannot_pin_us_to_a_bad_node(
    tmp_path,
):
    cookie = {"set-cookie": "F051234a800=pinned; path=/", "content-type": "text/html"}
    client, _calls = client_for(httpx.Response(200, content=GOOD_PDF, headers=cookie))

    fetch(client, tmp_path)

    assert not client.cookies  # nothing carried to the next request


def test_a_503_and_a_timeout_are_retried(tmp_path):
    client, _calls = client_for(
        served(b"busy", status=503), httpx.ReadTimeout("slow"), served(GOOD_PDF)
    )

    outcome = fetch(client, tmp_path)

    assert (outcome.status, outcome.attempts) == ("ok", 3)


def test_persistent_server_errors_give_up_as_error(tmp_path):
    client, _calls = client_for(served(b"busy", status=503))

    outcome = fetch(client, tmp_path)

    assert (outcome.status, outcome.attempts) == ("error", MAX_ATTEMPTS)
    assert "503" in outcome.error


def test_a_truncated_pdf_is_suspect_but_kept_for_inspection(tmp_path):
    client, _ = client_for(served(b"%PDF-1.7\n" + b"x" * 5000))

    outcome = fetch(client, tmp_path)

    assert outcome.status == "suspect"
    assert storage_path(tmp_path / "pdfs", outcome.sha256).exists()


def test_a_host_outside_cvm_is_refused_without_a_request(tmp_path):
    client, calls = client_for(served(GOOD_PDF))

    outcome = download_one(
        client, "https://evil.example.com/x.pdf", tmp_path, min_interval=0
    )

    assert outcome.status == "error" and calls == []


# --- Queue in Postgres ---------------------------------------------------------------


@pytest.fixture
def schema() -> Iterator[str]:
    name = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {name}")
    setup = psycopg.connect(
        settings.database_url, options=f"-c search_path={name},public"
    )
    migrate_module.migrate(setup)
    setup.execute(
        "INSERT INTO company (cvm_code, legal_name, status) VALUES (1023, 'BANCO', 'ATIVO')"
    )
    setup.execute(
        "INSERT INTO dfp_document (doc_id, cvm_code, ref_date, version, doc_category, received_at)"
        " VALUES (1, 1023, '2025-12-31', 1, 'DFP', '2026-02-01')"
    )
    setup.execute("INSERT INTO universe_company VALUES (1023, 'test')")
    for sequence in (1, 2):
        setup.execute(
            "INSERT INTO ipe_document (sequence_no, delivery_protocol, doc_key, version, cvm_code,"
            " category, delivered_at, presentation, link) VALUES (%s, %s, %s, 1, 1023,"
            " 'Fato Relevante', %s, 'AP', %s)",
            (
                sequence,
                f"p{sequence}",
                f"k{sequence}",
                f"2025-03-0{sequence}",
                f"https://www.rad.cvm.gov.br/x?numSequencia={sequence}",
            ),
        )
    setup.commit()
    setup.close()
    try:
        yield name
    finally:
        admin.execute(f"DROP SCHEMA {name} CASCADE")
        admin.close()


def connect(schema: str) -> psycopg.Connection:
    return psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )


def state(conn: psycopg.Connection) -> dict[int, tuple]:
    rows = conn.execute(
        "SELECT sequence_no, download_status, attempts, size_bytes, sha256 IS NOT NULL FROM ipe_document"
    ).fetchall()
    return {row[0]: row[1:] for row in rows}


@pytest.mark.integration
def test_process_next_records_the_result_newest_document_first(schema, tmp_path):
    client, _ = client_for(served(GOOD_PDF))
    with connect(schema) as conn:
        outcome = process_next(
            conn, client, tmp_path, min_interval=0, sleep=lambda _: None
        )
        result = state(conn)

    assert outcome.status == "ok"
    assert result[2] == (
        "ok",
        1,
        len(GOOD_PDF),
        True,
    )  # delivered 2025-03-02: the newest
    assert result[1][0] == "pending"


@pytest.mark.integration
def test_a_crash_midway_leaves_the_document_pending_and_the_run_resumes(
    schema, tmp_path, monkeypatch
):
    client, _ = client_for(served(GOOD_PDF))

    def crash(*args, **kwargs):
        raise KeyboardInterrupt  # stands in for kill -9: the transaction never commits

    with connect(schema) as conn:
        monkeypatch.setattr(pdf_download, "download_one", crash)
        with pytest.raises(KeyboardInterrupt):
            process_next(conn, client, tmp_path)
    monkeypatch.undo()

    with connect(schema) as conn:
        assert {s for s, *_ in state(conn).values()} == {"pending"}
        while process_next(
            conn, client, tmp_path, min_interval=0, sleep=lambda _: None
        ):
            pass
        assert {s for s, *_ in state(conn).values()} == {"ok"}
        assert (
            process_next(conn, client, tmp_path) is None
        )  # queue empty: a rerun does nothing


@pytest.mark.integration
def test_two_workers_never_take_the_same_document(schema, tmp_path):
    client, _ = client_for(served(GOOD_PDF))
    first, second = connect(schema), connect(schema)
    try:
        with first.transaction():
            held = first.execute(
                pdf_download.CLAIM
            ).fetchone()  # worker 1 holds a row lock
            taken = process_next(
                second, client, tmp_path, min_interval=0, sleep=lambda _: None
            )
            assert (
                taken is not None
            )  # worker 2 skipped the locked row and took the other one
            assert second.execute(
                "SELECT count(*) FROM ipe_document WHERE download_status = 'ok'"
            ).fetchone() == (1,)
            assert held[0] == 2
    finally:
        first.close()
        second.close()


@pytest.mark.integration
def test_error_documents_are_requeued_only_on_request(schema, tmp_path):
    client, _ = client_for(served(b"gone", status=404))
    with connect(schema) as conn:
        process_next(conn, client, tmp_path, min_interval=0, sleep=lambda _: None)
        assert (
            process_next(conn, client, tmp_path, min_interval=0, sleep=lambda _: None)
            is not None
        )
        assert (
            process_next(conn, client, tmp_path) is None
        )  # errors are not retried by themselves
        assert requeue_errors(conn) == 2
        assert {s for s, *_ in state(conn).values()} == {"pending"}


def test_the_migration_keeps_the_card_state_names():
    sql = (Path(__file__).parents[1] / "sql" / "009_pdf_download_state.sql").read_text()

    for name in ("pending", "ok", "not_pdf", "error", "suspect"):
        assert f"'{name}'" in sql


@pytest.mark.integration
def test_the_state_report_counts_every_state_and_lists_the_problems(schema, tmp_path):
    from dupla_entrada.ingest.pdf_report import render

    with connect(schema) as conn:
        conn.execute(
            "UPDATE ipe_document SET download_status = 'ok', size_bytes = 2000000, sha256 = 'a', attempts = 1 WHERE sequence_no = 1"
        )
        conn.execute(
            "UPDATE ipe_document SET download_status = 'error', attempts = 6, last_error = 'HTTP 404' WHERE sequence_no = 2"
        )
        text = render(conn)

    assert (
        "| ok | 1 |" in text and "| error | 1 |" in text and "| pending | 0 |" in text
    )
    assert "**2**" in text  # total of the corpus candidates
    assert "HTTP 404" in text
    assert "2 MB" in text  # sizes come out as numbers, not Decimals
