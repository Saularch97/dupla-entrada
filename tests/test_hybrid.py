"""Tests for rag/filters.py and rag/hybrid.py (card F2-08). No network: random vectors."""

import json
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import numpy as np
import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.rag.filters import Filters, where_clause
from dupla_entrada.rag.hybrid import (
    configure_session,
    hybrid_search,
    hybrid_search_sql,
    rrf,
    vector_search,
)

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
DIM = 1024

# --- pure: filters ---------------------------------------------------------------


def test_no_filters_still_gives_a_valid_condition():
    where, params = where_clause(None)
    assert "metadata @>" in where
    assert params["f_eq"] == "{}"


def test_filters_equality_keeps_only_the_ones_set():
    assert Filters(cvm_code=1, category="Fato Relevante").equality() == {
        "cvm_code": 1,
        "category": "Fato Relevante",
    }


def test_date_range_adds_bound_parameters_not_text():
    where, params = where_clause(
        Filters(ref_date_from=date(2025, 1, 1), ref_date_to=date(2025, 12, 31))
    )
    assert "%(f_from)s" in where and "%(f_to)s" in where
    assert params["f_from"] == date(2025, 1, 1)
    assert "2025" not in where


# --- pure: RRF, hand-made example ---------------------------------------------------
# k=60. Rankings: [a, b, c] and [b, d].
#   a: 1/61                = 0.016393...
#   b: 1/62 + 1/61         = 0.032522...  (second in one, first in the other)
#   c: 1/63                = 0.015873...
#   d: 1/62                = 0.016129...
# Order: b, a, d, c.


def test_rrf_known_result():
    result = rrf([["a", "b", "c"], ["b", "d"]])
    assert [cid for cid, _ in result] == ["b", "a", "d", "c"]
    scores = dict(result)
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["a"] == pytest.approx(1 / 61)
    assert scores["d"] == pytest.approx(1 / 62)


def test_rrf_uses_ranks_not_scores_so_a_missing_document_adds_nothing():
    assert dict(rrf([["a"], ["b"]])) == dict(rrf([["b"], ["a"]]))


def test_rrf_ties_are_broken_by_id():
    assert [c for c, _ in rrf([["z"], ["a"]])] == ["a", "z"]


def test_rrf_empty_rankings():
    assert rrf([]) == []
    assert rrf([[], []]) == []


def test_rrf_smaller_k_rewards_the_top_more():
    near_top = rrf([["a", "b"]], k=1)
    far = rrf([["a", "b"]], k=1000)
    ratio_top = near_top[0][1] / near_top[1][1]
    ratio_far = far[0][1] / far[1][1]
    assert ratio_top > ratio_far


# --- integration: isolated schema -----------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    for name in ("010_chunk.sql", "011_chunk_tsv.sql"):
        connection.execute((SQL_DIR / name).read_text(encoding="utf-8"))
    connection.commit()
    configure_session(connection)
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f"DROP SCHEMA {schema} CASCADE")  # only this test's schema
        admin.close()


def unit(rng: np.random.Generator) -> np.ndarray:
    v = rng.normal(size=DIM).astype(np.float32)
    return v / np.linalg.norm(v)


def add(
    conn: psycopg.Connection,
    cid: str,
    text: str,
    vector: np.ndarray,
    cvm_code: int = 1,
    ref_date: str = "2025-06-01",
) -> None:
    meta = json.dumps(
        {"cvm_code": cvm_code, "category": "Fato Relevante", "ref_date": ref_date}
    )
    conn.execute(
        "INSERT INTO chunk (chunk_id, origin, ref, position, text, text_hash, tokens,"
        " metadata, embedding, embedding_model)"
        " VALUES (%s, 'ipe:1', 'p', 0, %s, 'h', 1, %s::jsonb, %s, 'fake')",
        (cid, text, meta, vector),
    )


def test_hybrid_ranks_a_chunk_found_by_both_searches_first(conn):
    rng = np.random.default_rng(0)
    target = unit(rng)
    add(conn, "both", "recompra de ações aprovada", target)
    add(conn, "vec_only", "texto sem relação", target * 0.9 + unit(rng) * 0.1)
    add(conn, "lex_only", "outra recompra de ações", unit(rng))
    for i in range(5):
        add(conn, f"noise{i}", "assunto diverso", unit(rng))
    result = hybrid_search(conn, "recompra de ações", target, k=3)
    assert result[0].chunk_id == "both"
    assert {r.chunk_id for r in result} >= {"vec_only", "lex_only"}


def test_python_and_sql_versions_agree(conn):
    rng = np.random.default_rng(1)
    words = ["dividendos", "recompra", "fato relevante", "estatuto", "debêntures"]
    for i in range(60):
        add(
            conn,
            f"c{i:02d}",
            f"{words[i % 5]} {words[(i * 3) % 5]} item {i}",
            unit(rng),
        )
    query_vec = unit(rng)
    for query in ("dividendos recompra", "debêntures", "nada disso existe aqui"):
        for filters in (None, Filters(cvm_code=1), Filters(category="Outra")):
            py = hybrid_search(conn, query, query_vec, filters, k=10, pool=20)
            sql = hybrid_search_sql(conn, query, query_vec, filters, k=10, pool=20)
            assert [(r.chunk_id, r.score) for r in py] == [
                (r.chunk_id, r.score) for r in sql
            ]


def test_filters_apply_to_all_three_searches(conn):
    rng = np.random.default_rng(2)
    v = unit(rng)
    add(conn, "mine", "dividendos", v, cvm_code=7)
    add(conn, "other", "dividendos", v, cvm_code=8)
    for search in (hybrid_search, hybrid_search_sql):
        result = search(conn, "dividendos", v, Filters(cvm_code=7), 10)
        assert [r.chunk_id for r in result] == ["mine"]


def test_date_range_filter(conn):
    rng = np.random.default_rng(3)
    v = unit(rng)
    add(conn, "old", "dividendos", v, ref_date="2023-05-01")
    add(conn, "new", "dividendos", v, ref_date="2025-05-01")
    only_2025 = Filters(ref_date_from=date(2025, 1, 1), ref_date_to=date(2025, 12, 31))
    result = hybrid_search(conn, "dividendos", v, only_2025, 10)
    assert [r.chunk_id for r in result] == ["new"]


def test_selective_filter_returns_few_rows_without_iterative_scan(conn):
    """The HNSW index looks at ef_search candidates, then the filter removes most of them."""
    rng = np.random.default_rng(4)
    rows = [(f"n{i}", unit(rng), 1) for i in range(3000)]
    rows += [(f"rare{i}", unit(rng), 99) for i in range(5)]
    for cid, vec, code in rows:
        add(conn, cid, "assunto", vec, cvm_code=code)
    conn.commit()
    # a table this small would get an exact scan; force the index so the filter meets HNSW
    conn.execute("SET enable_seqscan = off")
    query_vec = unit(rng)
    only_rare = Filters(cvm_code=99)

    configure_session(conn, iterative=False)
    without = vector_search(conn, query_vec, only_rare, k=5)
    configure_session(conn, iterative=True)
    with_iterative = vector_search(conn, query_vec, only_rare, k=5)

    assert len(without) < 5  # the failure the card asks to show
    assert len(with_iterative) == 5  # what `iterative_scan = relaxed_order` fixes
    assert all(cid.startswith("rare") for cid in with_iterative)


def test_vector_search_orders_by_distance(conn):
    rng = np.random.default_rng(5)
    v = unit(rng)
    add(conn, "far", "x", unit(rng))
    add(conn, "near", "x", v)
    assert vector_search(conn, v, None, 2)[0] == "near"
