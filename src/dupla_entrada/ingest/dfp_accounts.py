"""Load the DFP statement CSVs into `dfp_account` (card F1-06).

Per file: stream rows -> validate (AccountRow) -> COPY into a staging table ->
upsert into `dfp_account`, all in ONE transaction, so a failure leaves no partial rows.

What the data forced (measured on the 2025 ZIP):
  * identical duplicate keys are common (10,295): they collapse into one row;
  * 119 duplicate keys carry DIFFERENT values (Brasil Terrenos Holding, Banco Votorantim:
    the same version was submitted twice). We cannot know which is right, so none of
    those keys is loaded; they go to a conflicts file. Missing is explicit, wrong is not.

Reconciliation (the proof the load is complete), per file:
    read      = valid + rejected
    valid     = distinct keys + identical duplicates collapsed + conflicting rows
    in the DB = distinct keys

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

import psycopg

from dupla_entrada.ingest.zip_reader import (
    AccountRow,
    PeriodOrder,
    ReadStats,
    Scale,
    iter_account_rows,
    iter_rows,
)

STATEMENT_FILE = re.compile(
    r"^dfp_cia_aberta_(?P<statement>BPA|BPP|DRE|DRA|DFC_MD|DFC_MI|DMPL|DVA)_(?P<scope>con|ind)_\d{4}\.csv$"
)
SCOPES = {"con": "consolidated", "ind": "individual"}
PERIOD_ORDERS = {PeriodOrder.LAST: "latest", PeriodOrder.PREVIOUS: "previous"}
SCALES = {Scale.UNIT: "unit", Scale.THOUSAND: "thousand"}

KEY = (
    "cvm_code", "ref_date", "version", "statement", "scope", "period_order",
    "account_code", "column_name",
)  # fmt: skip
VALUES = (
    "account_name", "original_value", "scale", "value_brl", "period_start",
    "fiscal_year_end", "is_fixed_account", "source_file",
)  # fmt: skip
ALL = KEY + VALUES
# What "the same row" means when two rows share a key (source_file is the same by construction).
CONTENT = ("account_name", "original_value", "scale", "value_brl", "period_start", "fiscal_year_end", "is_fixed_account")  # fmt: skip

KEY_SQL = ", ".join(KEY)
ALL_SQL = ", ".join(ALL)
CONTENT_SQL = ", ".join(CONTENT)


class ReconciliationError(Exception):
    """The numbers of a file do not add up. The transaction is rolled back."""


@dataclass
class FileStats:
    file: str
    read: int = 0
    valid: int = 0
    rejected: int = 0
    conflict_rows: int = 0
    conflict_keys: int = 0
    duplicates_collapsed: int = 0
    loaded: int = 0  # distinct keys, i.e. the rows this file must have in the database
    written: int = 0  # inserted or changed in this run; 0 on a second identical run


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------


def list_statement_files(zip_path: Path) -> list[tuple[str, str, str]]:
    """(member name, statement, scope) for each statement CSV of the ZIP, sorted by name."""
    with zipfile.ZipFile(zip_path) as archive:
        names = sorted(archive.namelist())
    found = []
    for name in names:
        if match := STATEMENT_FILE.match(name):
            found.append((name, match["statement"], SCOPES[match["scope"]]))
    return found


def to_db_row(
    account: AccountRow, statement: str, scope: str, source_file: str
) -> tuple:
    """Pure: one validated row as a tuple in the column order of ALL."""
    return (
        account.cvm_code, account.ref_date, account.version, statement, scope,
        PERIOD_ORDERS[account.period_order], account.account_code, account.column_name,
        account.account_name, account.original_value, SCALES[account.effective_scale], account.value_brl,
        account.period_start, account.fiscal_year_end, account.is_fixed_account, source_file,
    )  # fmt: skip


def check_reconciliation(stats: FileStats) -> None:
    if stats.read != stats.valid + stats.rejected:
        raise ReconciliationError(
            f"{stats.file}: read {stats.read} != valid {stats.valid} + rejected {stats.rejected}"
        )
    expected = stats.loaded + stats.duplicates_collapsed + stats.conflict_rows
    if stats.valid != expected:
        raise ReconciliationError(
            f"{stats.file}: valid {stats.valid} != loaded+collapsed+conflicts {expected}"
        )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

CREATE_STAGE = "CREATE TEMP TABLE stage_account (LIKE dfp_account INCLUDING DEFAULTS) ON COMMIT DROP"

FIND_CONFLICTS = f"""
SELECT {KEY_SQL} FROM stage_account GROUP BY {KEY_SQL}
HAVING count(DISTINCT ({CONTENT_SQL})) > 1
"""

UPSERT = f"""
INSERT INTO dfp_account ({ALL_SQL})
SELECT DISTINCT ON ({KEY_SQL}) {ALL_SQL} FROM stage_account ORDER BY {KEY_SQL}
ON CONFLICT ({KEY_SQL}) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in VALUES)}
WHERE ({", ".join(f"dfp_account.{c}" for c in VALUES)})
      IS DISTINCT FROM ({", ".join(f"EXCLUDED.{c}" for c in VALUES)})
"""


def _write_conflicts(conn: psycopg.Connection, path: Path) -> tuple[int, int]:
    """Write every row of every conflicting key to `path` (JSON Lines), then remove
    those keys from staging. Returns (conflicting keys, conflicting rows)."""
    keys = conn.execute(FIND_CONFLICTS).fetchall()
    if not keys:
        return 0, 0
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = 0
    with path.open("w", encoding="utf-8") as out:
        for key in keys:
            where = " AND ".join(f"{column} = %s" for column in KEY)
            variants = conn.execute(
                f"SELECT {ALL_SQL} FROM stage_account WHERE {where}", key
            ).fetchall()
            rows += len(variants)
            record = {
                "key": dict(zip(KEY, key, strict=True)),
                "variants": [dict(zip(ALL, v, strict=True)) for v in variants],
            }
            out.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            conn.execute(f"DELETE FROM stage_account WHERE {where}", key)
    return len(keys), rows


def load_file(
    conn: psycopg.Connection,
    zip_path: Path,
    member: str,
    statement: str,
    scope: str,
    zip_sha256: str,
    rejects_dir: Path,
) -> FileStats:
    """Load one statement CSV in one transaction. Raises (and rolls back) if it does not reconcile."""
    stats = FileStats(file=member)
    read_stats = ReadStats()
    rows = iter_account_rows(
        iter_rows(zip_path, member), read_stats, rejects_dir / f"{member}.rejects.jsonl"
    )

    with conn.transaction():
        # If the caller already has a transaction open, conn.transaction() is only a savepoint and
        # ON COMMIT DROP would not fire between files: always start from a clean staging table.
        conn.execute("DROP TABLE IF EXISTS pg_temp.stage_account")
        conn.execute(CREATE_STAGE)
        with (
            conn.cursor() as cursor,
            cursor.copy(f"COPY stage_account ({ALL_SQL}) FROM STDIN") as copy,
        ):
            for account in rows:
                copy.write_row(to_db_row(account, statement, scope, member))
        stats.read, stats.valid, stats.rejected = (
            read_stats.read,
            read_stats.valid,
            read_stats.rejected,
        )

        stats.conflict_keys, stats.conflict_rows = _write_conflicts(
            conn, rejects_dir / f"{member}.conflicts.jsonl"
        )
        stats.loaded = conn.execute(
            f"SELECT count(*) FROM (SELECT DISTINCT {KEY_SQL} FROM stage_account) k"
        ).fetchone()[0]  # type: ignore[index]
        stats.duplicates_collapsed = stats.valid - stats.conflict_rows - stats.loaded
        check_reconciliation(stats)

        cursor = conn.execute(UPSERT)
        stats.written = cursor.rowcount

        # Every key of this file must now exist in the database. Counting by source_file would be
        # wrong: rows of an older version stay (history is kept), so the table can hold more.
        in_db = conn.execute(
            f"SELECT count(*) FROM (SELECT DISTINCT {KEY_SQL} FROM stage_account) k JOIN dfp_account USING ({KEY_SQL})"
        ).fetchone()[0]  # type: ignore[index]
        if in_db != stats.loaded:
            raise ReconciliationError(
                f"{member}: {in_db} keys found in the database, expected {stats.loaded}"
            )

        previous = conn.execute(
            "SELECT count(*) FROM ingest_run WHERE file = %s", (member,)
        ).fetchone()[0]  # type: ignore[index]
        status = (
            "new" if previous == 0 else ("changed" if stats.written else "unchanged")
        )
        conn.execute(
            "INSERT INTO ingest_run (file, sha256, rows_loaded, rows_rejected, status) VALUES (%s, %s, %s, %s, %s)",
            (
                member,
                zip_sha256,
                stats.loaded,
                stats.rejected + stats.conflict_rows,
                status,
            ),
        )
    return stats


def load_accounts(
    conn: psycopg.Connection, zip_path: Path, rejects_dir: Path
) -> list[FileStats]:
    sha = file_sha256(zip_path)
    return [
        load_file(conn, zip_path, m, st, sc, sha, rejects_dir)
        for m, st, sc in list_statement_files(zip_path)
    ]


def main(zip_path: Path = Path("data/downloads/dfp_cia_aberta_2025.zip")) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        results = []
        for member, statement, scope in list_statement_files(zip_path):
            stats = load_file(
                conn,
                zip_path,
                member,
                statement,
                scope,
                file_sha256(zip_path),
                Path("data/rejects"),
            )
            results.append(stats)
            print(
                f"{member:42} read={stats.read:>7} loaded={stats.loaded:>7} written={stats.written:>7} "
                f"collapsed={stats.duplicates_collapsed:>5} conflicts={stats.conflict_rows:>3} rejected={stats.rejected}"
            )
    print(
        f"TOTAL loaded={sum(s.loaded for s in results)} written={sum(s.written for s in results)}  (Fonte: CVM)"
    )


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1])) if len(sys.argv) > 1 else main()
