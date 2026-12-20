"""Scheduled refresh and the freshness line (card F4-06). Database tests use an isolated schema."""

import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.freshness import SOURCE, freshness_line, last_check, source_line
from dupla_entrada.graph.answer import respond_node
from dupla_entrada.ingest import run_all
from dupla_entrada.ingest.pipeline import IngestResult
from dupla_entrada.ingest.run_all import default_years, refresh


@pytest.fixture
def conn(tmp_path, monkeypatch):
    name = f"test_{uuid.uuid4().hex[:12]}"
    try:
        admin = psycopg.connect(settings.database_url, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("database is not up")
    admin.execute(f"CREATE SCHEMA {name}")
    admin.execute(
        f"CREATE TABLE {name}.ingest_run (LIKE public.ingest_run INCLUDING ALL)"
    )
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={name}"
    )
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f"DROP SCHEMA {name} CASCADE")  # only this test's schema
        admin.close()


def fake_zip(tmp_path: Path, year: int) -> Path:
    path = tmp_path / f"dfp_cia_aberta_{year}.zip"
    path.write_bytes(b"zip-bytes-%d" % year)
    return path


def downloader(tmp_path, statuses=None, fail=()):
    calls = []

    def download(year: int):
        calls.append(year)
        if year in fail:
            raise RuntimeError("cvm.gov.br refused the download")
        return fake_zip(tmp_path, year), (statuses or {}).get(year, "unchanged")

    download.calls = calls
    return download


def test_default_years_are_the_last_closed_year_and_the_current_one():
    assert default_years(date(2026, 12, 20)) == [2025, 2026]


def test_an_unchanged_zip_is_checked_and_recorded(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(
        run_all, "ingest_dfp_zip", lambda c, p, r: IngestResult(p.name, skipped=True)
    )
    report = refresh(conn, [2025], download=downloader(tmp_path))
    assert report.ok and report.results == {2025: "unchanged"}
    assert conn.execute("select file, status from ingest_run").fetchall() == [
        ("dfp_cia_aberta_2025.zip", "unchanged")
    ]
    assert last_check(conn) is not None


def test_running_twice_changes_nothing_but_the_check_log(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(
        run_all, "ingest_dfp_zip", lambda c, p, r: IngestResult(p.name, skipped=True)
    )
    for _ in range(2):
        assert refresh(conn, [2025], download=downloader(tmp_path)).ok
    assert (
        conn.execute("select count(*) from ingest_run").fetchone()[0] == 2
    )  # two checks, no data rewritten


def test_a_second_refresh_exits_at_once_while_the_first_holds_the_lock(
    conn, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        run_all, "ingest_dfp_zip", lambda c, p, r: IngestResult(p.name, skipped=True)
    )
    other = psycopg.connect(settings.database_url, autocommit=True)
    other.execute("select pg_advisory_lock(%s)", (run_all.LOCK_KEY,))
    try:
        download = downloader(tmp_path)
        report = refresh(conn, [2025], download=download)
        assert report.ran is False and download.calls == []  # nothing was downloaded
    finally:
        other.execute("select pg_advisory_unlock(%s)", (run_all.LOCK_KEY,))
        other.close()


def test_the_lock_is_released_after_a_run_even_when_a_year_fails(
    conn, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        run_all, "ingest_dfp_zip", lambda c, p, r: IngestResult(p.name, skipped=True)
    )
    refresh(conn, [2025], download=downloader(tmp_path, fail={2025}))
    assert refresh(conn, [2026], download=downloader(tmp_path)).ran is True


def test_one_failing_year_does_not_stop_the_other_and_raises_an_alert(
    conn, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        run_all, "ingest_dfp_zip", lambda c, p, r: IngestResult(p.name, skipped=True)
    )
    alerts = []
    report = refresh(
        conn,
        [2025, 2026],
        download=downloader(tmp_path, fail={2025}),
        alert=alerts.append,
    )
    assert (
        not report.ok
        and list(report.failures) == [2025]
        and report.results == {2026: "unchanged"}
    )
    assert len(alerts) == 1 and "2025" in alerts[0] and "refused" in alerts[0]


def test_a_failure_while_loading_is_rolled_back_and_reported(
    conn, tmp_path, monkeypatch
):
    def broken(c, p, r):
        c.execute(
            "insert into ingest_run (file, sha256, status) values ('x', %s, 'new')",
            ("a" * 64,),
        )
        raise ValueError("bad csv")

    monkeypatch.setattr(run_all, "ingest_dfp_zip", broken)
    report = refresh(conn, [2025], download=downloader(tmp_path))
    assert "ValueError: bad csv" in report.failures[2025]
    assert (
        conn.execute("select count(*) from ingest_run").fetchone()[0] == 0
    )  # the half-written row is gone


def test_the_source_line_carries_the_date_of_the_last_check():
    assert source_line(None) == SOURCE
    assert (
        source_line(datetime(2026, 12, 20, 3, 0, tzinfo=UTC))
        == "Fonte: CVM (dados de 20/12/2026)"
    )


def test_the_freshness_line_is_cached_and_survives_a_database_error():
    clock = [0.0]
    line = freshness_line(
        "postgresql://nobody:x@127.0.0.1:1/none", ttl=60, clock=lambda: clock[0]
    )
    assert line() == SOURCE  # unreachable database: plain line, no exception
    clock[0] = 30
    assert line() == SOURCE


def test_respond_accepts_a_function_for_the_source_line():
    state = {
        "verdict": {"ok": True},
        "draft": "Texto.",
        "numeric_results": [],
        "evidence": [],
        "citations": [],
    }
    out = respond_node(lambda: "Fonte: CVM (dados de 01/01/2026)")(state)
    assert out["answer"].endswith("Fonte: CVM (dados de 01/01/2026)")
