"""Create (or refresh) the read-only Postgres role used by the agent's tools (card F3-11).

    uv run python scripts/create_readonly_role.py

Runs with the owner's DATABASE_URL. The password comes from READONLY_PASSWORD in `.env`, never from
the repository. Idempotent: running it twice leaves the same grants. The role gets SELECT on the
tables and views the tools read and nothing else: no writes, no DDL, and no access to the
checkpointer or Store tables (they hold conversations and user data).
"""

import psycopg
from psycopg import sql

from dupla_entrada.config import settings

ROLE = "dupla_readonly"
READABLE = [
    "company",
    "company_alias",
    "universe_company",
    "dfp_document",
    "dfp_account",
    "audit_report",
    "ipe_document",
    "chunk",
    "metric_definition",
    "lexeme_stat",
    "chunk_stat",
    "ingest_run",
    "v_current_dfp_document",
    "v_current_audit_opinion",
    "v_current_ipe_document",
    "v_corpus_candidate",
]


def main() -> None:
    if settings.readonly_password is None:
        raise SystemExit("set READONLY_PASSWORD in .env first")
    role = sql.Identifier(ROLE)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        database = conn.execute("select current_database()").fetchone()[0]
        exists = conn.execute(
            "select 1 from pg_roles where rolname = %s", (ROLE,)
        ).fetchone()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(
            sql.SQL(
                f"{verb} ROLE {{}} LOGIN PASSWORD {{}} NOSUPERUSER NOCREATEDB NOCREATEROLE"
            ).format(role, sql.Literal(settings.readonly_password.get_secret_value()))
        )
        conn.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role)
        )
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(database), role
            )
        )
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        conn.execute(
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(role)
        )
        for table in READABLE:
            conn.execute(
                sql.SQL("GRANT SELECT ON {} TO {}").format(sql.Identifier(table), role)
            )
    print(f"role {ROLE} ready: SELECT on {len(READABLE)} tables and views")


if __name__ == "__main__":
    main()
