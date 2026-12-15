"""E12: ingestion end to end (card F1-07, rules RN-04 and RN-16).

Synthetic mini ZIPs with 3 companies, loaded through the real pipeline into an
isolated schema. The four tests are the four E12 behaviours: run twice, restatement,
altered ZIP, error midway.
"""

import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.ingest.pipeline import ingest_dfp_zip

pytestmark = pytest.mark.integration

INDEX_HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;CATEG_DOC;ID_DOC;DT_RECEB;LINK_DOC"
)
STMT_HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;"
    "ORDEM_EXERC;DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA"
)
COMPANIES = {1023: "BCO BRASIL S.A.", 9512: "PETROBRAS", 4170: "VALE S.A."}


def statement_cells(
    code: int, name: str, version: int, year: str, order: str, cvm: str
) -> list[str]:
    """The 11 leading cells that every statement row shares."""
    cnpj = f"00.000.000/000{code % 10}-00"
    return [
        cnpj,
        f"{year}-12-31",
        str(version),
        name,
        cvm,
        "DF",
        "REAL",
        "MIL",
        order,
        f"{year}-01-01",
        f"{year}-12-31",
    ]


def build_zip(
    path: Path,
    versions: dict[int, int] | None = None,
    revenue: dict[int, str] | None = None,
    year: str = "2025",
    fail_in_dre_for: int | None = None,
) -> Path:
    """A mini DFP ZIP: index + DRE (consolidated) + BPA (consolidated), 3 companies.

    `versions` gives each company's VERSAO (default 1). Like the real CVM files, the
    statements hold rows only for the highest version of each company.
    """
    versions = {code: 1 for code in COMPANIES} | (versions or {})
    revenue = {code: "100.0000000000" for code in COMPANIES} | (revenue or {})
    index = [INDEX_HEADER]
    dre = [STMT_HEADER]
    bpa = [STMT_HEADER]
    for position, (code, name) in enumerate(COMPANIES.items()):
        doc_id = (
            int(year) * 10 + position + versions[code] * 100_000
        )  # a restated document has a new ID_DOC
        index.append(
            f"00.000.000/000{code % 10}-00;{year}-12-31;{versions[code]};{name};{code:06d};DFP;{doc_id};{year}-03-01;http://x/{doc_id}"
        )
        dre_cvm = f"{(code + 999999 if code == fail_in_dre_for else code):06d}"  # unknown company, DRE only
        for order in ("ÚLTIMO", "PENÚLTIMO"):
            args = (code, name, versions[code], year, order)
            dre.append(
                ";".join(
                    [
                        *statement_cells(*args, dre_cvm),
                        "3.01",
                        "Receitas",
                        revenue[code],
                        "S",
                    ]
                )
            )
            dre.append(
                ";".join(
                    [
                        *statement_cells(*args, dre_cvm),
                        "3.11",
                        "Lucro",
                        "10.0000000000",
                        "S",
                    ]
                )
            )
            bpa.append(
                ";".join(
                    [
                        *statement_cells(*args, f"{code:06d}"),
                        "1",
                        "Ativo Total",
                        "500.0000000000",
                        "S",
                    ]
                )
            )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"dfp_cia_aberta_{year}.csv", "\r\n".join(index).encode("latin-1")
        )
        archive.writestr(
            f"dfp_cia_aberta_DRE_con_{year}.csv", "\r\n".join(dre).encode("latin-1")
        )
        archive.writestr(
            f"dfp_cia_aberta_BPA_con_{year}.csv", "\r\n".join(bpa).encode("latin-1")
        )
    return path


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


def fingerprint(conn: psycopg.Connection) -> dict[str, str]:
    """An md5 of the full contents of each data table: equal fingerprints = equal state."""
    result = {}
    for table in ("company", "company_alias", "dfp_document", "dfp_account"):
        result[table] = conn.execute(
            f"SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM {table} t"
        ).fetchone()[0]  # type: ignore[index]
    return result


def count(conn: psycopg.Connection, sql: str) -> int:
    return conn.execute(sql).fetchone()[0]  # type: ignore[index]


# --- Test 1: running twice produces the same state -----------------------------------


def test_e12_1_running_the_load_twice_produces_the_same_state(conn, tmp_path):
    zip_path = build_zip(tmp_path / "dfp.zip")

    first = ingest_dfp_zip(conn, zip_path, tmp_path / "rejects")
    state_after_first = fingerprint(conn)
    second = ingest_dfp_zip(conn, zip_path, tmp_path / "rejects")

    assert not first.skipped
    assert second.skipped  # nothing was even read
    assert fingerprint(conn) == state_after_first
    assert (
        count(conn, "SELECT count(*) FROM dfp_account") == 18
    )  # 3 companies x 2 periods x 3 accounts
    assert count(conn, "SELECT count(*) FROM dfp_document") == 3


def test_e12_1b_forcing_a_second_pass_still_changes_nothing(conn, tmp_path):
    """Even without the skip, the upsert alone keeps the state identical."""
    zip_path = build_zip(tmp_path / "dfp.zip")
    ingest_dfp_zip(conn, zip_path, tmp_path / "rejects")
    state = fingerprint(conn)
    conn.execute(
        "DELETE FROM ingest_run"
    )  # forget that the ZIP was loaded, so it is processed again
    conn.commit()

    result = ingest_dfp_zip(conn, zip_path, tmp_path / "rejects")

    assert not result.skipped
    assert sum(f.written for f in result.files) == 0
    assert fingerprint(conn) == state


# --- Test 2: a v2 arriving becomes current without deleting v1 ------------------------


def test_e12_2_a_v2_becomes_current_and_v1_is_kept(conn, tmp_path):
    ingest_dfp_zip(conn, build_zip(tmp_path / "v1.zip"), tmp_path / "rejects")

    # The CVM rewrites the ZIP: Banco do Brasil is now version 2 with a corrected revenue.
    restated = build_zip(
        tmp_path / "v2.zip", versions={1023: 2}, revenue={1023: "777.0000000000"}
    )
    ingest_dfp_zip(conn, restated, tmp_path / "rejects")

    current = conn.execute(
        "SELECT version, is_restated FROM v_current_dfp_document WHERE cvm_code = 1023"
    ).fetchall()
    assert current == [(2, True)]
    versions_kept = conn.execute(
        "SELECT version FROM dfp_document WHERE cvm_code = 1023 ORDER BY 1"
    ).fetchall()
    assert versions_kept == [(1,), (2,)]  # v1 was not deleted
    # The history survives even where the source dropped it: the old v1 values stay in dfp_account.
    values = dict(conn.execute(
        "SELECT version, value_brl FROM dfp_account WHERE cvm_code = 1023 AND account_code = '3.01' AND period_order = 'latest'"
    ).fetchall())  # fmt: skip
    assert values == {1: 100_000, 2: 777_000}
    # Companies that did not change are untouched and still version 1.
    assert (
        count(conn, "SELECT count(*) FROM v_current_dfp_document WHERE version = 1")
        == 2
    )


# --- Test 3: an altered ZIP reprocesses only itself ---------------------------------------


def test_e12_3_an_altered_zip_reprocesses_only_itself(conn, tmp_path):
    zip_a = build_zip(tmp_path / "a.zip", year="2024")
    zip_b = build_zip(tmp_path / "b.zip", year="2025")
    rejects = tmp_path / "rejects"
    ingest_dfp_zip(conn, zip_a, rejects)
    ingest_dfp_zip(conn, zip_b, rejects)
    runs_before = count(conn, "SELECT count(*) FROM ingest_run")

    # Only the 2025 ZIP is altered (a restated revenue for Vale).
    zip_b = build_zip(tmp_path / "b.zip", year="2025", revenue={4170: "555.0000000000"})
    result_a = ingest_dfp_zip(conn, zip_a, rejects)
    result_b = ingest_dfp_zip(conn, zip_b, rejects)

    assert result_a.skipped  # untouched ZIP: not even read
    assert not result_b.skipped
    assert (
        sum(f.written for f in result_b.files) == 2
    )  # only Vale's revenue: latest + previous rows
    assert (
        count(conn, "SELECT count(*) FROM ingest_run") == runs_before + 2
    )  # only b's two CSVs were logged
    changed = conn.execute(
        "SELECT value_brl FROM dfp_account WHERE cvm_code = 4170 AND ref_date = '2025-12-31' AND account_code = '3.01' AND period_order = 'latest'"
    ).fetchone()
    assert changed == (555_000,)
    untouched = conn.execute(
        "SELECT value_brl FROM dfp_account WHERE cvm_code = 4170 AND ref_date = '2024-12-31' AND account_code = '3.01' AND period_order = 'latest'"
    ).fetchone()
    assert untouched == (100_000,)


# --- Test 4: an error midway rolls back, no partial rows ------------------------------------


def test_e12_4_an_error_midway_leaves_no_partial_rows_and_a_rerun_completes(
    conn, tmp_path
):
    broken = build_zip(
        tmp_path / "broken.zip", fail_in_dre_for=9512
    )  # DRE has a row of an unknown company

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        ingest_dfp_zip(conn, broken, tmp_path / "rejects")
    conn.rollback()

    # BPA is loaded before DRE (sorted by name) and committed on its own; DRE rolled back entirely.
    assert (
        count(conn, "SELECT count(*) FROM dfp_account WHERE statement = 'DRE'") == 0
    )  # no partial rows
    assert count(conn, "SELECT count(*) FROM dfp_account WHERE statement = 'BPA'") == 6
    assert (
        count(conn, "SELECT count(*) FROM ingest_run WHERE file LIKE '%DRE%'") == 0
    )  # failure is not recorded as done

    # The ZIP is not considered ingested, so the fixed file is processed in full.
    fixed = build_zip(tmp_path / "broken.zip")
    result = ingest_dfp_zip(conn, fixed, tmp_path / "rejects")

    assert not result.skipped
    assert count(conn, "SELECT count(*) FROM dfp_account") == 18
