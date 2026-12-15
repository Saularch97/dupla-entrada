"""Tests for ingest/dfp_index.py and the view in sql/002 (card F1-05)."""

import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.ingest.dfp_index import (
    STUB_STATUS,
    DocumentRecord,
    find_index_csv,
    iter_documents,
    load_index,
)

HEADER = "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;CATEG_DOC;ID_DOC;DT_RECEB;LINK_DOC"


def line(doc_id: int, version: int = 1, cvm: str = "001023", ref: str = "2025-12-31",
         received: str = "2026-02-11", name: str = "BCO BRASIL S.A.", cnpj: str = "00.000.000/0001-91") -> str:  # fmt: skip
    return f"{cnpj};{ref};{version};{name};{cvm};DFP;{doc_id};{received};http://example.test/{doc_id}"


def make_zip(
    tmp_path: Path, lines: list[str], index_name: str = "dfp_cia_aberta_2025.csv"
) -> Path:
    path = tmp_path / "dfp.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(index_name, "\r\n".join([HEADER, *lines]).encode("latin-1"))
        archive.writestr(
            "dfp_cia_aberta_DRE_con_2025.csv", b"other;file\r\n"
        )  # not the index
    return path


# --- Pure --------------------------------------------------------------------------


def test_index_csv_is_found_among_the_statement_files_whatever_the_year(tmp_path):
    assert (
        find_index_csv(make_zip(tmp_path, [line(1)], "dfp_cia_aberta_2031.csv"))
        == "dfp_cia_aberta_2031.csv"
    )


def test_documents_are_parsed_with_dates_and_an_integer_cvm_code(tmp_path):
    records = iter_documents(make_zip(tmp_path, [line(154715, received="2026-02-11")]))

    assert records[0].cvm_code == 1023  # the leading zero of the DFP is gone
    assert records[0].doc_id == 154715
    assert str(records[0].received_at) == "2026-02-11"


def test_a_year_end_in_march_keeps_its_real_reference_date(tmp_path):
    """F4: the fiscal year is not the calendar year; ref_date is stored as given."""
    record = iter_documents(make_zip(tmp_path, [line(1, ref="2025-03-31")]))[0]

    assert str(record.ref_date) == "2025-03-31"
    assert isinstance(record, DocumentRecord)


# --- Integration ---------------------------------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection)
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(
            f"DROP SCHEMA {schema} CASCADE"
        )  # only the schema this test created
        admin.close()


def current(conn: psycopg.Connection) -> dict[tuple[int, str], tuple[int, bool]]:
    rows = conn.execute(
        "SELECT cvm_code, ref_date::text, version, is_restated FROM v_current_dfp_document"
    ).fetchall()
    return {(cvm, ref): (version, restated) for cvm, ref, version, restated in rows}


@pytest.mark.integration
def test_load_inserts_documents_and_is_idempotent(conn, tmp_path):
    path = make_zip(
        tmp_path, [line(1), line(2, cvm="009512", name="PETROBRAS", cnpj="33")]
    )

    first = load_index(conn, path)
    versions_before = conn.execute(
        "SELECT doc_id, xmin::text FROM dfp_document ORDER BY 1"
    ).fetchall()
    second = load_index(conn, path)

    assert (first.documents, first.written) == (2, 2)
    assert (second.written, second.stub_companies, second.aliases) == (0, 0, 0)
    assert conn.execute("SELECT count(*) FROM dfp_document").fetchone() == (2,)
    assert (
        conn.execute(
            "SELECT doc_id, xmin::text FROM dfp_document ORDER BY 1"
        ).fetchall()
        == versions_before
    )


@pytest.mark.integration
def test_company_missing_from_the_registry_gets_a_marked_stub(conn, tmp_path):
    conn.execute(
        "INSERT INTO company (cvm_code, cnpj, legal_name, status) VALUES (1023, '1', 'REAL NAME', 'ATIVO')"
    )
    conn.commit()

    stats = load_index(
        conn,
        make_zip(tmp_path, [line(1), line(2, cvm="080152", name="NEW CO", cnpj="9")]),
    )

    assert stats.stub_companies == 1  # only the unknown company
    assert conn.execute(
        "SELECT status FROM company WHERE cvm_code = 80152"
    ).fetchone() == (STUB_STATUS,)
    assert conn.execute(
        "SELECT status, legal_name FROM company WHERE cvm_code = 1023"
    ).fetchone() == ("ATIVO", "REAL NAME")
    names = conn.execute(
        "SELECT alias FROM company_alias WHERE cvm_code = 1023"
    ).fetchall()
    assert names == [
        ("BCO BRASIL S.A.",)
    ]  # the DFP name is kept as an alias of the real company


@pytest.mark.integration
def test_inserting_a_v2_changes_which_document_is_current(conn, tmp_path):
    """Done when: a new, higher version takes over as the current document."""
    load_index(conn, make_zip(tmp_path, [line(10, version=1)]))
    assert current(conn) == {(1023, "2025-12-31"): (1, False)}

    load_index(
        conn,
        make_zip(
            tmp_path, [line(10, version=1), line(11, version=2, received="2026-03-01")]
        ),
    )

    assert current(conn) == {
        (1023, "2025-12-31"): (2, True)
    }  # v2 current, flagged restated
    assert conn.execute("SELECT count(*) FROM dfp_document").fetchone() == (
        2,
    )  # history kept


@pytest.mark.integration
def test_current_is_per_company_and_reference_date(conn, tmp_path):
    load_index(
        conn,
        make_zip(
            tmp_path,
            [
                line(1, version=1, ref="2024-12-31"),
                line(2, version=3, ref="2025-12-31"),
                line(3, version=1, ref="2025-12-31"),
                line(4, version=2, cvm="009512", name="PETROBRAS", cnpj="33"),
            ],
        ),
    )

    assert current(conn) == {
        (1023, "2024-12-31"): (1, False),
        (1023, "2025-12-31"): (3, True),
        (9512, "2025-12-31"): (2, True),
    }


@pytest.mark.integration
def test_two_documents_with_the_same_version_pick_the_latest_received(conn, tmp_path):
    """Banco Votorantim 2025 v1 has two ID_DOC in the real CVM index."""
    load_index(
        conn,
        make_zip(
            tmp_path,
            [line(159651, received="2026-07-23"), line(161735, received="2026-10-17")],
        ),
    )

    assert conn.execute("SELECT count(*) FROM v_current_dfp_document").fetchone() == (
        1,
    )
    assert conn.execute("SELECT doc_id FROM v_current_dfp_document").fetchone() == (
        161735,
    )


@pytest.mark.integration
def test_a_changed_link_is_updated(conn, tmp_path):
    load_index(conn, make_zip(tmp_path, [line(1)]))
    changed = line(1).replace("example.test", "other.test")

    stats = load_index(conn, make_zip(tmp_path, [changed]))

    assert stats.written == 1
    assert conn.execute("SELECT doc_link FROM dfp_document").fetchone() == (
        "http://other.test/1",
    )
