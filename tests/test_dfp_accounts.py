"""Tests for ingest/dfp_accounts.py (card F1-06). Integration tests use a throw-away schema."""

import json
import uuid
import zipfile
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.ingest.dfp_accounts import (
    FileStats,
    ReconciliationError,
    check_reconciliation,
    list_statement_files,
    load_accounts,
    to_db_row,
)
from dupla_entrada.ingest.zip_reader import AccountRow

HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;"
    "ORDEM_EXERC;DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA"
)
DMPL_HEADER = HEADER.replace("DT_FIM_EXERC;CD_CONTA", "DT_FIM_EXERC;COLUNA_DF;CD_CONTA")


def line(code="3.01", value="100.0000000000", order="ÚLTIMO", scale="MIL", cvm="001023",
         name="Receitas", version="1", column=None) -> str:  # fmt: skip
    cells = ["00.000.000/0001-91", "2025-12-31", version, "BCO", cvm, "DRE", "REAL", scale, order,
             "2025-01-01", "2025-12-31"]  # fmt: skip
    if column is not None:
        cells.append(column)
    cells += [code, name, value, "S"]
    return ";".join(cells)


def make_zip(tmp_path: Path, files: dict[str, list[str]]) -> Path:
    path = tmp_path / "dfp.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, lines in files.items():
            header = DMPL_HEADER if "DMPL" in name else HEADER
            archive.writestr(
                name, ("\r\n".join([header, *lines]) + "\r\n").encode("latin-1")
            )
        archive.writestr(
            "dfp_cia_aberta_2025.csv", b"index;file\r\n"
        )  # not a statement
        archive.writestr("dfp_cia_aberta_parecer_2025.csv", b"other;file\r\n")
    return path


DRE = "dfp_cia_aberta_DRE_con_2025.csv"
BPA = "dfp_cia_aberta_BPA_ind_2025.csv"
DMPL = "dfp_cia_aberta_DMPL_con_2025.csv"

# --- Pure ----------------------------------------------------------------------------


def test_only_statement_files_are_listed_with_statement_and_scope(tmp_path):
    zip_path = make_zip(
        tmp_path, {DRE: [line()], BPA: [line()], DMPL: [line(column="Capital")]}
    )

    assert list_statement_files(zip_path) == [
        (BPA, "BPA", "individual"),
        (DMPL, "DMPL", "consolidated"),
        (DRE, "DRE", "consolidated"),
    ]


def test_to_db_row_converts_names_scale_and_value_to_reais():
    raw = dict(
        zip(
            HEADER.split(";"),
            line(value="319462104.0000000000").split(";"),
            strict=True,
        )
    )
    account = AccountRow.model_validate(raw)

    row = to_db_row(account, "DRE", "consolidated", DRE)

    assert row[3:6] == ("DRE", "consolidated", "latest")
    assert row[9:12] == (
        Decimal("319462104.0000000000"),
        "thousand",
        Decimal(319462104000),
    )
    assert row[-1] == DRE


def test_reconciliation_accepts_balanced_numbers_and_rejects_unbalanced():
    ok = FileStats(
        "f",
        read=10,
        valid=9,
        rejected=1,
        loaded=6,
        duplicates_collapsed=2,
        conflict_rows=1,
    )
    check_reconciliation(ok)

    with pytest.raises(ReconciliationError):
        check_reconciliation(
            FileStats(
                "f",
                read=10,
                valid=9,
                rejected=1,
                loaded=6,
                duplicates_collapsed=1,
                conflict_rows=1,
            )
        )


# --- Integration -----------------------------------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection)
    connection.execute(
        "INSERT INTO company (cvm_code, legal_name) VALUES (1023, 'BCO BRASIL S.A.')"
    )
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(
            f"DROP SCHEMA {schema} CASCADE"
        )  # only the schema this test created
        admin.close()


def count(conn: psycopg.Connection, where: str = "true") -> int:
    return conn.execute(f"SELECT count(*) FROM dfp_account WHERE {where}").fetchone()[0]  # type: ignore[index]


@pytest.mark.integration
def test_load_converts_scale_and_reconciles(conn, tmp_path):
    zip_path = make_zip(
        tmp_path,
        {
            DRE: [
                line("3.01", "319462104.0000000000"),
                line("3.02", "5.5000000000", scale="UNIDADE"),
            ]
        },
    )

    [stats] = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert (stats.read, stats.valid, stats.loaded, stats.written) == (2, 2, 2, 2)
    rows = dict(
        conn.execute("SELECT account_code, value_brl FROM dfp_account").fetchall()
    )
    assert rows == {"3.01": Decimal(319462104000), "3.02": Decimal("5.5")}
    assert count(conn, f"source_file = '{DRE}'") == 2


@pytest.mark.integration
def test_second_run_changes_nothing(conn, tmp_path):
    zip_path = make_zip(tmp_path, {DRE: [line("3.01"), line("3.02")]})
    load_accounts(conn, zip_path, tmp_path / "rejects")
    before = conn.execute(
        "SELECT account_code, xmin::text FROM dfp_account ORDER BY 1"
    ).fetchall()

    [second] = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert second.written == 0
    assert (
        conn.execute(
            "SELECT account_code, xmin::text FROM dfp_account ORDER BY 1"
        ).fetchall()
        == before
    )
    statuses = [
        s
        for (s,) in conn.execute(
            "SELECT status FROM ingest_run ORDER BY run_id"
        ).fetchall()
    ]
    assert statuses == ["new", "unchanged"]


@pytest.mark.integration
def test_a_changed_value_is_updated_and_flagged_changed(conn, tmp_path):
    load_accounts(
        conn,
        make_zip(tmp_path, {DRE: [line("3.01", "100.0000000000")]}),
        tmp_path / "r",
    )

    [stats] = load_accounts(
        conn,
        make_zip(tmp_path, {DRE: [line("3.01", "250.0000000000")]}),
        tmp_path / "r",
    )

    assert stats.written == 1
    assert conn.execute("SELECT original_value FROM dfp_account").fetchone() == (
        Decimal(250),
    )
    assert conn.execute(
        "SELECT status FROM ingest_run ORDER BY run_id DESC LIMIT 1"
    ).fetchone() == ("changed",)


@pytest.mark.integration
def test_identical_duplicates_collapse_and_are_counted(conn, tmp_path):
    zip_path = make_zip(
        tmp_path, {DRE: [line("3.01"), line("3.01"), line("3.01"), line("3.02")]}
    )

    [stats] = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert (
        stats.valid,
        stats.loaded,
        stats.duplicates_collapsed,
        stats.conflict_rows,
    ) == (4, 2, 2, 0)
    assert count(conn) == 2


@pytest.mark.integration
def test_conflicting_duplicates_are_not_loaded_and_go_to_a_file(conn, tmp_path):
    zip_path = make_zip(
        tmp_path,
        {
            DRE: [
                line("3.01", "100.0000000000"),
                line("3.01", "999.0000000000"),
                line("3.02"),
            ]
        },
    )

    [stats] = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert (stats.conflict_keys, stats.conflict_rows, stats.loaded) == (1, 2, 1)
    assert [
        c for (c,) in conn.execute("SELECT account_code FROM dfp_account").fetchall()
    ] == ["3.02"]
    record = json.loads(
        (tmp_path / "rejects" / f"{DRE}.conflicts.jsonl").read_text(encoding="utf-8")
    )
    assert record["key"]["account_code"] == "3.01"
    assert {v["original_value"] for v in record["variants"]} == {
        "100.0000000000",
        "999.0000000000",
    }


@pytest.mark.integration
def test_invalid_rows_are_rejected_and_counted_not_loaded(conn, tmp_path):
    zip_path = make_zip(
        tmp_path,
        {
            DRE: [
                line("3.01"),
                line("3.02", "not a number"),
                line("3.03", scale="MILHAO"),
            ]
        },
    )

    [stats] = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert (stats.read, stats.valid, stats.rejected, stats.loaded) == (3, 1, 2, 1)


@pytest.mark.integration
def test_dmpl_column_name_is_part_of_the_key(conn, tmp_path):
    zip_path = make_zip(
        tmp_path,
        {
            DMPL: [
                line("5.01", column="Capital Social"),
                line("5.01", column="Reservas"),
            ]
        },
    )

    [stats] = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert (stats.loaded, stats.duplicates_collapsed, stats.conflict_rows) == (2, 0, 0)
    assert {
        c for (c,) in conn.execute("SELECT column_name FROM dfp_account").fetchall()
    } == {"Capital Social", "Reservas"}


@pytest.mark.integration
def test_balance_sheet_without_start_date_loads_with_a_null_period_start(
    conn, tmp_path
):
    """BPA/BPP files have no DT_INI_EXERC column at all."""
    header = HEADER.replace("DT_INI_EXERC;", "")
    cells = line().split(";")
    del cells[9]  # DT_INI_EXERC
    path = tmp_path / "dfp.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            BPA, ("\r\n".join([header, ";".join(cells)]) + "\r\n").encode("latin-1")
        )

    load_accounts(conn, path, tmp_path / "rejects")

    assert conn.execute("SELECT period_start FROM dfp_account").fetchone() == (None,)


@pytest.mark.integration
def test_a_failure_midway_leaves_no_partial_rows(conn, tmp_path):
    """Company 999 does not exist: the foreign key fails and the whole file rolls back."""
    zip_path = make_zip(tmp_path, {DRE: [line("3.01"), line("3.02", cvm="000999")]})

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        load_accounts(conn, zip_path, tmp_path / "rejects")

    conn.rollback()
    assert count(conn) == 0
    assert conn.execute("SELECT count(*) FROM ingest_run").fetchone() == (0,)


@pytest.mark.integration
def test_one_file_failing_does_not_undo_files_already_loaded(conn, tmp_path):
    zip_path = make_zip(tmp_path, {BPA: [line("1")], DRE: [line("3.01", cvm="000999")]})

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        load_accounts(conn, zip_path, tmp_path / "rejects")

    conn.rollback()
    assert (
        count(conn, f"source_file = '{BPA}'") == 1
    )  # BPA (sorted first) was committed
    assert count(conn, f"source_file = '{DRE}'") == 0


@pytest.mark.integration
def test_two_files_load_even_if_the_connection_already_has_a_transaction_open(
    conn, tmp_path
):
    """Regression: ON COMMIT DROP does not fire inside an outer transaction (found by E12)."""
    zip_path = make_zip(tmp_path, {BPA: [line("1")], DRE: [line("3.01")]})
    conn.execute(
        "SELECT 1"
    )  # opens a transaction: conn.transaction() is now a savepoint

    stats = load_accounts(conn, zip_path, tmp_path / "rejects")

    assert [s.loaded for s in stats] == [1, 1]
