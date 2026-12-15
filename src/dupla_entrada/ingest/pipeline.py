"""DFP ingestion pipeline: one ZIP -> documents -> accounts (cards F1-05, F1-06, F1-07; rule RN-16).

A ZIP whose files were all loaded before with the same sha256 is skipped entirely, so
an altered ZIP reprocesses only itself and a second run does no work.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

from dataclasses import dataclass, field
from pathlib import Path

import psycopg

from dupla_entrada.ingest.dfp_accounts import (
    FileStats,
    file_sha256,
    list_statement_files,
    load_accounts,
)
from dupla_entrada.ingest.dfp_index import IndexStats, load_index


@dataclass
class IngestResult:
    zip_name: str
    skipped: bool
    index: IndexStats | None = None
    files: list[FileStats] = field(default_factory=list)


def is_already_ingested(
    conn: psycopg.Connection, zip_path: Path, zip_sha256: str
) -> bool:
    """True if every statement CSV of this ZIP has an ingest_run with this exact sha256."""
    members = [member for member, _, _ in list_statement_files(zip_path)]
    if not members:
        return False
    with (
        conn.transaction()
    ):  # commits on exit, so the loads below start on a clean connection
        loaded = conn.execute(
            "SELECT count(DISTINCT file) FROM ingest_run WHERE sha256 = %s AND file = ANY(%s)",
            (zip_sha256, members),
        ).fetchone()
    return loaded is not None and loaded[0] == len(members)


def ingest_dfp_zip(
    conn: psycopg.Connection, zip_path: Path, rejects_dir: Path
) -> IngestResult:
    """Load one DFP ZIP, or skip it if it was already loaded unchanged."""
    if is_already_ingested(conn, zip_path, file_sha256(zip_path)):
        return IngestResult(zip_path.name, skipped=True)
    index = load_index(conn, zip_path)  # documents first: the statements refer to them
    return IngestResult(
        zip_path.name,
        skipped=False,
        index=index,
        files=load_accounts(conn, zip_path, rejects_dir),
    )


def main(zip_path: Path = Path("data/downloads/dfp_cia_aberta_2025.zip")) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        result = ingest_dfp_zip(conn, zip_path, Path("data/rejects"))
    if result.skipped:
        print(f"{result.zip_name}: already loaded unchanged, skipped  (Fonte: CVM)")
    else:
        assert result.index is not None
        print(
            f"{result.zip_name}: documents={result.index.documents} "
            f"accounts_loaded={sum(f.loaded for f in result.files)} "
            f"accounts_written={sum(f.written for f in result.files)}  (Fonte: CVM)"
        )


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1])) if len(sys.argv) > 1 else main()
