"""How current the data is, for the "Fonte: CVM" line of every answer (card F4-06)."""

from collections.abc import Callable
from datetime import datetime
from time import monotonic

import psycopg

SOURCE = "Fonte: CVM"


def last_check(conn: psycopg.Connection) -> datetime | None:
    """The last time a statements ZIP was loaded or confirmed up to date."""
    row = conn.execute(
        "SELECT max(started_at) FROM ingest_run WHERE status IN ('new', 'changed', 'unchanged')"
    ).fetchone()
    return row[0] if row else None


def source_line(checked: datetime | None) -> str:
    if checked is None:
        return SOURCE
    return f"{SOURCE} (dados de {checked.strftime('%d/%m/%Y')})"


def freshness_line(
    database_url: str, ttl: float = 600.0, clock: Callable[[], float] = monotonic
) -> Callable[[], str]:
    """A function returning the source line; the database is asked at most once per `ttl` seconds,
    and a database error falls back to the plain line instead of breaking an answer."""
    cached: list = []  # [(expires_at, line)]

    def line() -> str:
        now = clock()
        if cached and now < cached[0][0]:
            return cached[0][1]
        try:
            with psycopg.connect(database_url, connect_timeout=3) as conn:
                text = source_line(last_check(conn))
        except psycopg.Error:
            text = SOURCE
        cached[:] = [(now + ttl, text)]
        return text

    return line
