"""Scheduled refresh of the CVM statements (card F4-06).

    uv run python -m dupla_entrada.ingest.run_all            # years: this one and the previous one
    uv run python -m dupla_entrada.ingest.run_all 2024 2025

For each year: download the DFP ZIP (only `cvm.gov.br`, >= 1.5 s between requests, skipped when the
server's copy is unchanged), load it (skipped when already loaded with the same hash), and record
the check in `ingest_run`, so "data as of" means "the last time we looked and it was current".

Safety:
- A Postgres **advisory lock** makes two refreshes unable to run at once (a second one exits at once).
- A failure on one year does not stop the others, is printed, is sent to `ALERT_WEBHOOK_URL` when
  set, and makes the exit code 1 so a scheduler marks the run as failed.
- Idempotent: running it twice in a row changes nothing the second time.

What it does NOT refresh: the IPE catalog, the PDF downloads and the embeddings of the document
corpus. Those steps download many files and spend embedding credits, so they stay manual commands
(see README).

Source of the data: CVM, Portal Dados Abertos, ODbL licence ("Fonte: CVM").
"""

import hashlib
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import httpx
import psycopg

from dupla_entrada.config import settings
from dupla_entrada.ingest.download import fetch
from dupla_entrada.ingest.pipeline import ingest_dfp_zip

LOCK_KEY = 7_204_002  # one refresh at a time per database
URL = (
    "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{year}.zip"
)
DOWNLOADS = Path("data/downloads")
MANIFEST = DOWNLOADS / "manifest.json"
REJECTS = Path("data/rejects")


@dataclass
class RefreshReport:
    ran: bool = True  # False: another refresh held the lock
    results: dict[int, str] = field(
        default_factory=dict
    )  # year -> new / changed / unchanged
    failures: dict[int, str] = field(default_factory=dict)  # year -> error message

    @property
    def ok(self) -> bool:
        return self.ran and not self.failures


def default_years(today: date | None = None) -> list[int]:
    """The statements of the last closed year are filed during the following year, so refresh both."""
    year = (today or date.today()).year
    return [year - 1, year]


def record_check(conn: psycopg.Connection, zip_path: Path, status: str) -> None:
    """Add a row to `ingest_run` for a ZIP that was checked and found unchanged (a loaded or changed
    ZIP already has its own rows from the loader)."""
    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    conn.execute(
        "INSERT INTO ingest_run (file, sha256, status) VALUES (%s, %s, %s)",
        (zip_path.name, sha, status),
    )
    conn.commit()


def refresh(
    conn: psycopg.Connection,
    years: list[int],
    *,
    download: Callable[[int], tuple[Path, str]],
    alert: Callable[[str], None] = lambda message: None,
) -> RefreshReport:
    """Refresh each year under the advisory lock. `download(year)` returns (zip path, fetch status)."""
    locked = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]
    if not locked:
        return RefreshReport(ran=False)
    report = RefreshReport()
    try:
        for year in years:
            try:
                path, status = download(year)
                loaded = ingest_dfp_zip(conn, path, REJECTS)
                if loaded.skipped:
                    record_check(conn, path, "unchanged")
                report.results[year] = status
            except Exception as error:  # noqa: BLE001  one year failing must not stop the others
                conn.rollback()
                report.failures[year] = f"{type(error).__name__}: {error}"[:300]
        if report.failures:
            alert(
                f"CVM refresh failed for {sorted(report.failures)}: {report.failures}"
            )
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        conn.commit()
    return report


def cvm_download(year: int) -> tuple[Path, str]:
    dest = DOWNLOADS / f"dfp_cia_aberta_{year}.zip"
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    result = fetch(URL.format(year=year), dest, MANIFEST)
    return dest, result.status


def webhook_alert(url: str) -> Callable[[str], None]:
    def send(message: str) -> None:
        try:
            httpx.post(url, json={"text": message}, timeout=10)
        except httpx.HTTPError as error:
            print(f"alert could not be sent: {error}", file=sys.stderr)

    return send


def main(argv: list[str]) -> int:
    import os

    years = [int(a) for a in argv] or default_years()
    webhook = os.environ.get("ALERT_WEBHOOK_URL")
    started = time.perf_counter()
    with psycopg.connect(settings.database_url) as conn:
        report = refresh(
            conn,
            years,
            download=cvm_download,
            alert=webhook_alert(webhook) if webhook else lambda m: None,
        )
    print(
        json.dumps(
            {
                "event": "refresh",
                "ran": report.ran,
                "results": report.results,
                "failures": report.failures,
                "seconds": round(time.perf_counter() - started, 1),
            }
        )
    )
    if not report.ran:
        print("another refresh is running; nothing done", file=sys.stderr)
        return 0
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
