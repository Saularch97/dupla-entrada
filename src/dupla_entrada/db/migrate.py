"""Hand-rolled SQL migrations (card F1-03).

Applies every `sql/*.sql` file once, in name order. Each file runs inside its own
transaction together with the row that records it in `schema_migrations`, so a
failing file leaves nothing behind. Running it again applies nothing.

    uv run python -m dupla_entrada.db.migrate
"""

import hashlib
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "sql"
LOCK_KEY = 7_204_001  # arbitrary constant: one migrator at a time per database

CREATE_TRACKING_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     text PRIMARY KEY,           -- file name, e.g. 001_init.sql
    checksum    text NOT NULL,              -- sha256 of the file when it was applied
    applied_at  timestamptz NOT NULL DEFAULT now()
)
"""


class MigrationError(Exception):
    """A migration cannot be applied safely."""


def list_migration_files(directory: Path) -> list[Path]:
    """The `.sql` files of a directory, in the order they must be applied."""
    return sorted(directory.glob("*.sql"), key=lambda path: path.name)


def checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply the pending migrations. Returns the names applied in this run."""
    conn.execute(CREATE_TRACKING_TABLE)
    conn.commit()
    conn.execute(
        "SELECT pg_advisory_lock(%s)", (LOCK_KEY,)
    )  # session lock, released below
    try:
        applied = dict(
            conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
        )
        conn.commit()  # no transaction open: each file below gets a real one

        newly_applied: list[str] = []
        for path in list_migration_files(directory):
            sql = path.read_text(encoding="utf-8")
            digest = checksum(sql)
            if path.name in applied:
                if applied[path.name] != digest:
                    raise MigrationError(
                        f"{path.name} was edited after it was applied. "
                        "Add a new migration file instead of changing an old one."
                    )
                continue
            with conn.transaction():
                conn.execute(sql)
                conn.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (path.name, digest),
                )
            newly_applied.append(path.name)
        return newly_applied
    finally:
        conn.rollback()  # clear a failed transaction before using the connection again
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        conn.commit()


def main() -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        applied = migrate(conn)
    if applied:
        print("Applied:", ", ".join(applied))
    else:
        print("Nothing to apply: the database is up to date.")


if __name__ == "__main__":
    main()
