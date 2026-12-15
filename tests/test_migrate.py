"""Tests for db/migrate.py and sql/001_init.sql (card F1-03).

Pure tests need nothing. Integration tests need the database from
`docker compose up -d`; each one runs in its own throw-away schema, so the
real tables are never touched.
"""

import uuid
from collections.abc import Iterator
from decimal import Decimal

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import (
    MIGRATIONS_DIR,
    MigrationError,
    checksum,
    list_migration_files,
    migrate,
)

# --- Pure logic ----------------------------------------------------------------


def test_migration_files_are_listed_in_name_order(tmp_path):
    for name in ("010_b.sql", "002_a.sql", "001_init.sql", "notes.txt"):
        (tmp_path / name).write_text("SELECT 1;")

    assert [p.name for p in list_migration_files(tmp_path)] == [
        "001_init.sql",
        "002_a.sql",
        "010_b.sql",
    ]


def test_checksum_changes_with_any_edit():
    assert checksum("SELECT 1;") == checksum("SELECT 1;")
    assert checksum("SELECT 1;") != checksum("SELECT 2;")


def test_the_repo_has_the_expected_migrations():
    names = [p.name for p in list_migration_files(MIGRATIONS_DIR)]

    assert names[:3] == [
        "000_extensions.sql",
        "001_init.sql",
        "002_current_dfp_document_view.sql",
    ]


# --- Integration: isolated schema --------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    """A connection whose search_path is a fresh schema, dropped afterwards."""
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema}"
    )
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(
            f"DROP SCHEMA {schema} CASCADE"
        )  # only the schema this test created
        admin.close()


def tables(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
    ).fetchall()
    return {name for (name,) in rows}


@pytest.mark.integration
def test_first_run_applies_everything_and_second_run_does_nothing(conn):
    on_disk = [p.name for p in list_migration_files(MIGRATIONS_DIR)]
    first = migrate(conn)
    second = migrate(conn)

    assert first == on_disk  # every file in sql/, in order
    assert second == []
    assert {
        "company",
        "company_alias",
        "dfp_document",
        "dfp_account",
        "audit_report",
        "ingest_run",
        "schema_migrations",
    } <= tables(conn)
    assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone() == (
        len(on_disk),
    )


@pytest.mark.integration
def test_failing_migration_rolls_back_completely(conn, tmp_path):
    (tmp_path / "001_bad.sql").write_text(
        "CREATE TABLE half_done (id int); SELECT * FROM does_not_exist;"
    )

    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate(conn, tmp_path)

    assert "half_done" not in tables(conn)  # the DDL was rolled back
    assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone() == (0,)


@pytest.mark.integration
def test_editing_an_applied_migration_is_refused(conn, tmp_path):
    migration = tmp_path / "001_a.sql"
    migration.write_text("CREATE TABLE t (id int);")
    migrate(conn, tmp_path)

    migration.write_text("CREATE TABLE t (id int, extra int);")

    with pytest.raises(MigrationError, match="edited after it was applied"):
        migrate(conn, tmp_path)


@pytest.mark.integration
def test_new_file_after_the_first_run_is_applied_alone(conn, tmp_path):
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a (id int);")
    migrate(conn, tmp_path)
    (tmp_path / "002_b.sql").write_text("CREATE TABLE b (id int);")

    assert migrate(conn, tmp_path) == ["002_b.sql"]


# --- Integration: what the schema enforces -----------------------------------


@pytest.fixture
def schema_conn(conn) -> psycopg.Connection:
    migrate(conn)
    conn.execute(
        "INSERT INTO company (cvm_code, legal_name) VALUES (1023, 'BCO BRASIL S.A.')"
    )
    conn.commit()
    return conn


ACCOUNT = """
INSERT INTO dfp_account (cvm_code, ref_date, version, statement, scope, period_order,
    account_code, account_name, original_value, scale, value_brl, fiscal_year_end,
    is_fixed_account, source_file)
VALUES (1023, '2025-12-31', 1, 'DRE', 'consolidated', 'latest', '3.01', 'Receitas',
    %(original)s, %(scale)s, %(brl)s, '2025-12-31', true, 'f.csv')
"""


@pytest.mark.integration
def test_dfp_account_has_the_composite_primary_key_from_the_spec(schema_conn):
    rows = schema_conn.execute(
        """
        SELECT a.attname FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
        WHERE i.indrelid = 'dfp_account'::regclass AND i.indisprimary
        """
    ).fetchall()

    assert {name for (name,) in rows} == {
        "cvm_code",
        "ref_date",
        "version",
        "statement",
        "scope",
        "period_order",
        "account_code",
        "column_name",
    }


@pytest.mark.integration
def test_scale_and_value_brl_must_agree(schema_conn):
    ok = {
        "original": Decimal("319462104.0000000000"),
        "scale": "thousand",
        "brl": Decimal(319462104000),
    }
    schema_conn.execute(ACCOUNT, ok)

    wrong = {**ok, "brl": Decimal(319462104)}  # forgot to multiply by 1000
    schema_conn.execute("DELETE FROM dfp_account")
    with pytest.raises(psycopg.errors.CheckViolation):
        schema_conn.execute(ACCOUNT, wrong)


@pytest.mark.integration
def test_numeric_keeps_ten_decimals_and_fits_trillions(schema_conn):
    value = Decimal("3066169000000.1234567891")
    schema_conn.execute(ACCOUNT, {"original": value, "scale": "unit", "brl": value})

    stored = schema_conn.execute("SELECT value_brl FROM dfp_account").fetchone()

    assert stored == (value,)  # exact, no float rounding


@pytest.mark.integration
def test_duplicate_primary_key_is_refused(schema_conn):
    row = {"original": Decimal(1), "scale": "unit", "brl": Decimal(1)}
    schema_conn.execute(ACCOUNT, row)

    with pytest.raises(psycopg.errors.UniqueViolation):
        schema_conn.execute(ACCOUNT, row)


@pytest.mark.integration
def test_unknown_company_and_unknown_scale_are_refused(schema_conn):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        schema_conn.execute(
            ACCOUNT.replace("1023", "999999"),
            {"original": Decimal(1), "scale": "unit", "brl": Decimal(1)},
        )
    schema_conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        schema_conn.execute(
            ACCOUNT, {"original": Decimal(1), "scale": "MILHAO", "brl": Decimal(1)}
        )


@pytest.mark.integration
def test_only_one_current_document_per_company_and_date(schema_conn):
    insert = """
        INSERT INTO dfp_document (doc_id, cvm_code, ref_date, version, doc_category, received_at, is_current)
        VALUES (%s, 1023, '2025-12-31', %s, 'DFP', '2026-02-11', %s)
    """
    schema_conn.execute(insert, (1, 1, True))
    schema_conn.execute(insert, (2, 2, False))  # a restated version that is not current

    with pytest.raises(psycopg.errors.UniqueViolation):
        schema_conn.execute(insert, (3, 3, True))


@pytest.mark.integration
def test_same_period_key_may_have_two_documents_as_in_the_real_data(schema_conn):
    """Banco Votorantim 2025 v1 has two ID_DOC in the CVM index: the schema must accept it."""
    insert = """
        INSERT INTO dfp_document (doc_id, cvm_code, ref_date, version, doc_category, received_at)
        VALUES (%s, 1023, '2025-12-31', 1, 'DFP', %s)
    """
    schema_conn.execute(insert, (159651, "2026-07-23"))
    schema_conn.execute(insert, (161735, "2026-10-17"))

    assert schema_conn.execute("SELECT count(*) FROM dfp_document").fetchone() == (2,)
