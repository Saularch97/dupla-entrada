"""Mini benchmark for card F1-06: row-by-row INSERT vs executemany vs COPY.

    uv run python scripts/benchmark_load.py [rows]

Loads the first N valid rows of the 2025 consolidated income statement into a TEMP
table shaped like `dfp_account` (nothing real is touched; the table vanishes at exit).
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, "src")

from dupla_entrada.config import settings
from dupla_entrada.db.conn import get_conn
from dupla_entrada.ingest.dfp_accounts import ALL, ALL_SQL, to_db_row
from dupla_entrada.ingest.zip_reader import ReadStats, iter_account_rows, iter_rows

ZIP = Path("data/downloads/dfp_cia_aberta_2025.zip")
MEMBER = "dfp_cia_aberta_DRE_con_2025.csv"


def load_rows(limit: int) -> list[tuple]:
    accounts = iter_account_rows(iter_rows(ZIP, MEMBER), ReadStats(), Path("/dev/null"))
    rows = []
    for account in accounts:
        rows.append(to_db_row(account, "DRE", "consolidated", MEMBER))
        if len(rows) == limit:
            break
    return rows


def timed(label: str, count: int, action) -> None:
    start = time.perf_counter()
    action()
    seconds = time.perf_counter() - start
    print(
        f"{label:28} {count:>7} rows  {seconds:7.3f}s  {count / seconds:>10,.0f} rows/s"
    )


def main(n: int = 5000) -> None:
    placeholders = ", ".join(["%s"] * len(ALL))
    insert = f"INSERT INTO bench ({ALL_SQL}) VALUES ({placeholders})"
    small, everything = load_rows(n), load_rows(10**9)
    with get_conn(settings.database_url) as conn:
        conn.execute("CREATE TEMP TABLE bench (LIKE dfp_account INCLUDING DEFAULTS)")

        def reset() -> None:
            conn.execute("TRUNCATE bench")

        def one_by_one() -> None:
            with conn.cursor() as cursor:
                for row in small:
                    cursor.execute(insert, row)

        def many() -> None:
            with conn.cursor() as cursor:
                cursor.executemany(insert, small)

        def copy(rows: list[tuple]) -> None:
            with (
                conn.cursor() as cursor,
                cursor.copy(f"COPY bench ({ALL_SQL}) FROM STDIN") as writer,
            ):
                for row in rows:
                    writer.write_row(row)

        timed("INSERT row by row", len(small), one_by_one)
        reset()
        timed("executemany", len(small), many)
        reset()
        timed("COPY", len(small), lambda: copy(small))
        reset()
        timed("COPY (whole file)", len(everything), lambda: copy(everything))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 5000)
