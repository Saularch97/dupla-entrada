"""Integration tests: need the database from `docker compose up -d`."""

import math

import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.conn import get_conn

pytestmark = pytest.mark.integration


def test_select_one() -> None:
    with get_conn(settings.database_url) as conn:
        row = conn.execute("SELECT 1").fetchone()

    assert row == (1,)


def test_get_conn_returns_open_connection_and_with_closes_it() -> None:
    conn = get_conn(settings.database_url)
    assert not conn.closed

    with conn:
        conn.execute("SELECT 1")

    assert conn.closed


def test_required_extensions_are_installed() -> None:
    with get_conn(settings.database_url) as conn:
        rows = conn.execute("SELECT extname FROM pg_extension").fetchall()

    installed = {name for (name,) in rows}
    assert {"vector", "pg_trgm", "unaccent"} <= installed


def test_cosine_distance_operator() -> None:
    a, b = [1, 2, 3], [1, 2, 4]
    dot = sum(x * y for x, y in zip(a, b))
    similarity = dot / (math.hypot(*a) * math.hypot(*b))

    with get_conn(settings.database_url) as conn:
        row = conn.execute(
            "SELECT %s::vector <=> %s::vector", (str(a), str(b))
        ).fetchone()

    assert row is not None
    # `<=>` is a distance: 1 - cosine similarity.
    assert row[0] == pytest.approx(1 - similarity, abs=1e-6)


def test_identical_vectors_have_zero_distance() -> None:
    with get_conn(settings.database_url) as conn:
        row = conn.execute("SELECT '[1,2,3]'::vector <=> '[1,2,3]'::vector").fetchone()

    assert row is not None
    assert row[0] == pytest.approx(0.0, abs=1e-9)
