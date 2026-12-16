"""Polite, resumable download of IPE PDFs (card F2-02, rule RN-19).

* One document at a time, at least 1.5 s between requests (project rule).
* The queue is the `ipe_document` table: a document is claimed with
  `SELECT ... FOR UPDATE SKIP LOCKED` inside a transaction that also records the result.
  `kill -9` rolls the transaction back, so the document is simply still `pending`.
* A PDF is recognised by its leading bytes (`%PDF`), never by `Content-Type` (F13).
* Files are content-addressed: `data/pdfs/<sha256[:2]>/<sha256>.pdf`.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import hashlib
import os
import random
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import httpx
import psycopg

from dupla_entrada.ingest.download import (
    ALLOWED_HOSTS,
    MIN_INTERVAL_SECONDS,
    _wait_for_turn,
    is_host_allowed,
)

Status = Literal["ok", "not_pdf", "error", "suspect"]

MAX_BYTES = 100 * 1024 * 1024
MAX_ATTEMPTS = 8  # per run and document; the count is also stored
# 35-40% of requests get an empty HTML page instead of the PDF (measured on 200 documents,
# and a document that failed 5 times in a row served its PDF 5 times in 8 tries by hand): 8 tries.
HTML_GIVE_UP_AT = 8
MIN_PDF_BYTES = 1024  # a smaller "PDF" is an empty shell
RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504}


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------


def is_pdf(body: bytes) -> bool:
    """The PDF header may follow a few junk bytes, but sits in the first 1 KB."""
    return b"%PDF" in body[:1024]


def classify_body(body: bytes) -> Status:
    """`ok`, `suspect` (PDF-looking but truncated or tiny) or `not_pdf`."""
    if not is_pdf(body):
        return "not_pdf"
    if len(body) < MIN_PDF_BYTES or b"%%EOF" not in body[-2048:]:
        return "suspect"
    return "ok"


def backoff_seconds(attempt: int, rng: random.Random | None = None) -> float:
    """Exponential backoff with jitter: ~2 s, 4 s, 8 s ... capped at 30 s (before jitter)."""
    jitter = (rng or random).uniform(0.5, 1.5)
    return min(30.0, 2.0**attempt) * jitter


def storage_path(root: Path, sha256: str) -> Path:
    return root / sha256[:2] / f"{sha256}.pdf"


def text_snippet(body: bytes, limit: int = 200) -> str:
    return " ".join(body.decode("utf-8", errors="replace").split())[:limit]


# ---------------------------------------------------------------------------
# Network and disk
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    status: Status
    attempts: int
    sha256: str | None = None
    size_bytes: int | None = None
    error: str | None = None


def store_file(root: Path, body: bytes) -> str:
    """Write the body atomically under its hash; same content means the same file."""
    sha256 = hashlib.sha256(body).hexdigest()
    path = storage_path(root, sha256)
    if path.exists():
        return sha256
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{sha256[:8]}.")
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(body)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return sha256


def _get(client: httpx.Client, url: str) -> bytes:
    """One GET, body capped at MAX_BYTES. Raises `_Retry` or `_Fatal`.

    Cookies are dropped after every request. The server sets a load-balancer cookie
    (`F051234a800`); keeping it pins the client to one node, and a node that answers an
    empty HTML page then does so forever (measured: 30 failures in a row with cookies,
    35-40% of requests without).
    """
    try:
        with client.stream("GET", url) as response:
            if response.status_code in RETRY_STATUSES:
                raise _Retry(f"HTTP {response.status_code}")
            if response.status_code != 200:
                raise _Fatal(f"HTTP {response.status_code}")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_bytes(64 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise _Fatal(f"body larger than {MAX_BYTES} bytes")
                chunks.append(chunk)
            return b"".join(chunks)
    except httpx.TransportError as error:  # timeouts, resets, DNS: worth another try
        raise _Retry(f"{type(error).__name__}: {error}") from error
    finally:
        client.cookies.clear()


class _Retry(Exception):
    pass


class _Fatal(Exception):
    pass


def download_one(
    client: httpx.Client,
    url: str,
    root: Path,
    *,
    min_interval: float = MIN_INTERVAL_SECONDS,
    sleep=time.sleep,
) -> Outcome:
    """Fetch one document and classify it. Retries transient failures and HTML answers."""
    if not is_host_allowed(url, ALLOWED_HOSTS):
        return Outcome("error", 0, error=f"host not allowed: {url}")
    last_error = "unknown"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if attempt > 1:
            sleep(backoff_seconds(attempt - 1))
        _wait_for_turn(min_interval)
        try:
            body = _get(client, url)
        except _Fatal as error:
            return Outcome("error", attempt, error=str(error))
        except _Retry as error:
            last_error = str(error)
            continue
        status = classify_body(body)
        if status == "not_pdf":  # maybe a cold document: ask again before giving up
            last_error = f"not a PDF: {text_snippet(body)}"
            if attempt >= HTML_GIVE_UP_AT:
                return Outcome("not_pdf", attempt, error=last_error)
            continue
        sha256 = store_file(root, body)  # `suspect` is stored too, for inspection
        error = None if status == "ok" else "no %%EOF at the end or under 1 KB"
        return Outcome(status, attempt, sha256, len(body), error)
    return Outcome("error", MAX_ATTEMPTS, error=last_error)


# ---------------------------------------------------------------------------
# Queue (Postgres)
# ---------------------------------------------------------------------------

CLAIM = """
SELECT sequence_no, link FROM ipe_document
WHERE download_status = 'pending'
  AND sequence_no IN (SELECT sequence_no FROM v_corpus_candidate)
ORDER BY delivered_at DESC, sequence_no
LIMIT 1
FOR UPDATE SKIP LOCKED
"""
RECORD = """
UPDATE ipe_document SET download_status = %s, attempts = attempts + %s, sha256 = %s,
    size_bytes = %s, last_error = %s, downloaded_at = now()
WHERE sequence_no = %s
"""


@dataclass
class RunStats:
    processed: int = 0
    by_status: dict[str, int] = field(default_factory=dict)


def process_next(
    conn: psycopg.Connection, client: httpx.Client, root: Path, **kwargs
) -> Outcome | None:
    """Claim, download and record one document in ONE transaction. None if the queue is empty."""
    with conn.transaction():
        row = conn.execute(CLAIM).fetchone()
        if row is None:
            return None
        sequence_no, link = row
        outcome = download_one(client, link, root, **kwargs)
        conn.execute(
            RECORD,
            (
                outcome.status,
                outcome.attempts,
                outcome.sha256,
                outcome.size_bytes,
                outcome.error,
                sequence_no,
            ),
        )
    return outcome


def requeue_errors(conn: psycopg.Connection) -> int:
    """Put `error` and `not_pdf` documents back in the queue (explicit, never automatic)."""
    with conn.transaction():
        return conn.execute(
            "UPDATE ipe_document SET download_status = 'pending' WHERE download_status IN ('error', 'not_pdf')"
        ).rowcount


def run(
    conn: psycopg.Connection,
    root: Path,
    limit: int | None = None,
    progress_every: int = 25,
) -> RunStats:
    stats = RunStats()
    with httpx.Client(timeout=30.0) as client:  # redirects off: no host escape
        while limit is None or stats.processed < limit:
            outcome = process_next(conn, client, root)
            if outcome is None:
                break
            stats.processed += 1
            stats.by_status[outcome.status] = stats.by_status.get(outcome.status, 0) + 1
            if stats.processed % progress_every == 0:
                print(f"{stats.processed} done {stats.by_status}", flush=True)
    return stats


def main() -> None:
    import argparse

    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    parser = argparse.ArgumentParser(
        description="Download the pending IPE PDFs (Fonte: CVM)"
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--retry-errors", action="store_true")
    args = parser.parse_args()
    with get_conn(settings.database_url) as conn:
        if args.retry_errors:
            print(f"requeued {requeue_errors(conn)} documents")
        stats = run(conn, Path("data/pdfs"), args.limit)
    print(f"finished: processed={stats.processed} {stats.by_status}")


if __name__ == "__main__":
    main()
