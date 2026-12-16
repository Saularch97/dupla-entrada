"""Load the MVP universe (`seeds/mvp_universe.csv`) into `universe_company` (card F2-01, D-02).

A code that is not in `company` stops the load: a typo must not shrink the universe silently.
"""

import csv
from pathlib import Path

import psycopg

UPSERT = """
INSERT INTO universe_company (cvm_code, reason) VALUES (%s, %s)
ON CONFLICT (cvm_code) DO UPDATE SET reason = EXCLUDED.reason
WHERE universe_company.reason IS DISTINCT FROM EXCLUDED.reason
"""


def read_seed(path: Path) -> list[tuple[int, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return [(int(row["cvm_code"]), row["reason"]) for row in csv.DictReader(file)]


def load_universe(conn: psycopg.Connection, path: Path) -> int:
    """Upsert the seed. Returns how many rows were inserted or changed."""
    seed = read_seed(path)
    known = {code for (code,) in conn.execute("SELECT cvm_code FROM company")}
    unknown = sorted({code for code, _ in seed} - known)
    if unknown:
        raise ValueError(f"cvm_code not in company: {unknown}")
    written = 0
    with conn.transaction(), conn.cursor() as cursor:
        for code, reason in seed:
            cursor.execute(UPSERT, (code, reason))
            written += cursor.rowcount
    return written


def main(path: Path = Path("seeds/mvp_universe.csv")) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        print(f"universe rows written={load_universe(conn, path)}")


if __name__ == "__main__":
    main()
