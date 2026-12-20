"""The agent's tools connect with a role that can only read (card F3-11)."""

import psycopg
import pytest

from dupla_entrada.config import settings


@pytest.fixture
def conn():
    if not settings.readonly_database_url:
        pytest.skip("READONLY_DATABASE_URL not configured")
    try:
        connection = psycopg.connect(settings.readonly_database_url, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("read-only role not created (run scripts/create_readonly_role.py)")
    yield connection
    connection.close()


def test_the_role_can_read_the_tables_the_tools_use(conn):
    assert conn.execute("select count(*) from company").fetchone()[0] > 0
    assert conn.execute("select count(*) from v_current_dfp_document").fetchone()[0] > 0
    assert conn.execute("select count(*) from chunk").fetchone()[0] > 0


WRITES = [
    "insert into company (cvm_code, legal_name) values (999999, 'x')",
    "update company set legal_name = 'x' where false",
    "delete from company where false",
    "drop table company",
    "truncate chunk",
    "create table intruder (id int)",
    "alter table company add column leak text",
]


@pytest.mark.parametrize("statement", WRITES)
def test_writes_and_ddl_fail_in_the_read_only_session(conn, statement):
    # layer 1: the role's sessions start read-only
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute(statement)


@pytest.mark.parametrize("statement", WRITES)
def test_writes_and_ddl_fail_for_lack_of_privilege_even_if_read_only_is_switched_off(
    conn, statement
):
    # layer 2: a role can switch its own default off, so the grants must stop it on their own
    conn.execute("set default_transaction_read_only = off")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)


def test_the_default_is_read_only_even_for_temporary_tables(conn):
    assert conn.execute("show default_transaction_read_only").fetchone()[0] == "on"
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        conn.execute("create temp table t (id int)")


def test_the_role_cannot_see_conversations_or_user_data(conn):
    for table in ("checkpoints", "checkpoint_writes", "store"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"select * from {table} limit 1")


def test_the_role_is_not_a_superuser(conn):
    assert conn.execute(
        "select rolsuper, rolcreaterole, rolcreatedb from pg_roles where rolname = current_user"
    ).fetchone() == (False, False, False)
