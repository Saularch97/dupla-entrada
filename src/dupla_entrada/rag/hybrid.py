"""Vector search and hybrid search (dense vectors + sparse BM25 fused with RRF) (card F2-08, RN-24).

Used by the `retrieve` node. Two rankings are fused by default: the vector one and BM25
(decision 58). The `ts_rank_cd` modes (`any`, `all`, `rare`) can still be passed in `modes`.

Two implementations of the same thing, so each can check the other:
    `hybrid_search`      three queries + `rrf` in plain Python
    `hybrid_search_sql`  one SQL query with CTEs

RRF fuses ranks, not scores: cosine distance and BM25 live on different scales.
`configure_session` must run on a connection before any vector query (HNSW settings).
Source: CVM ("Fonte: CVM").
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from dupla_entrada.rag.filters import Filters, where_clause
from dupla_entrada.rag.lexical import (
    TSQUERY,
    Match,
    bm25_sql,
    bm25_stats,
    lexical_search,
    rare_query,
)

LEXICAL_MODES: tuple[Match, ...] = (
    "bm25",
)  # sparse ranking in the fusion (decision 58)
LEXICAL_WEIGHT = (
    0.5  # weight of each lexical ranking against the vector one (decision 33)
)
RRF_K = 60  # the usual value from the RRF paper; not tuned here
POOL = 50  # how deep each ranking goes before fusion
EF_SEARCH = 200  # decision 29
SCORE_DIGITS = (
    12  # both implementations round, so float summation order cannot flip ties
)


@dataclass(frozen=True)
class Result:
    chunk_id: str
    score: float
    origin: str
    ref: str
    text: str
    metadata: dict


# --- pure logic -----------------------------------------------------------------


def rrf(
    rankings: list[list[str]],
    k: int = RRF_K,
    weights: Sequence[float] | None = None,
) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion: score(d) = sum over rankings of weight / (k + rank), rank from 1.

    A document missing from a ranking adds nothing for it. `weights` (one per ranking, default
    all 1) lets a weak ranking count less. Ties are broken by id, so the result is deterministic.
    """
    weights = weights if weights is not None else [1.0] * len(rankings)
    if len(weights) != len(rankings):
        raise ValueError("one weight per ranking")
    scores: dict[str, float] = {}
    for ranking, weight in zip(rankings, weights, strict=True):
        for position, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (k + position)
    rounded = {cid: round(s, SCORE_DIGITS) for cid, s in scores.items()}
    return sorted(rounded.items(), key=lambda item: (-item[1], item[0]))


# --- I/O ------------------------------------------------------------------------


def configure_session(conn: psycopg.Connection, iterative: bool = True) -> None:
    """HNSW settings for this connection.

    `iterative_scan = relaxed_order` keeps scanning the index until enough rows pass the
    filter (up to `hnsw.max_scan_tuples`); without it a selective filter such as one company
    can leave fewer than k rows (decision 31). Results may then be slightly out of order, so
    callers sort by distance.
    """
    register_vector(conn)
    conn.execute("SELECT set_config('hnsw.ef_search', %s, false)", (str(EF_SEARCH),))
    mode = "relaxed_order" if iterative else "off"
    conn.execute("SELECT set_config('hnsw.iterative_scan', %s, false)", (mode,))


def vector_search(
    conn: psycopg.Connection,
    vector: np.ndarray,
    filters: Filters | None = None,
    k: int = 10,
) -> list[str]:
    """Chunk ids ordered by cosine distance, closest first."""
    where, params = where_clause(filters)
    params |= {"vec": vector, "k": k}
    rows = conn.execute(
        f"""SELECT chunk_id FROM
              (SELECT chunk_id, embedding <=> %(vec)s AS dist FROM chunk
               WHERE embedding IS NOT NULL AND {where}
               ORDER BY embedding <=> %(vec)s LIMIT %(k)s) s
            ORDER BY dist, chunk_id""",
        params,
    ).fetchall()
    return [r[0] for r in rows]


FETCH_SQL = """SELECT chunk_id, origin, ref, text, metadata FROM chunk
               WHERE chunk_id = ANY(%s)"""


def fetch_results(
    conn: psycopg.Connection, fused: list[tuple[str, float]]
) -> list[Result]:
    rows = {r[0]: r for r in conn.execute(FETCH_SQL, ([c for c, _ in fused],))}
    return [Result(cid, score, *rows[cid][1:]) for cid, score in fused]


def hybrid_search(
    conn: psycopg.Connection,
    query: str,
    vector: np.ndarray,
    filters: Filters | None = None,
    k: int = 10,
    pool: int = POOL,
    modes: tuple[Match, ...] = LEXICAL_MODES,
    lexical_weight: float | None = None,
) -> list[Result]:
    """Plain-Python version: the vector ranking plus one per lexical mode, then `rrf`."""
    weight = LEXICAL_WEIGHT if lexical_weight is None else lexical_weight
    rankings = [vector_search(conn, vector, filters, pool)]
    rankings += [
        [h.chunk_id for h in lexical_search(conn, query, filters, pool, mode)]
        for mode in modes
    ]
    weights = [1.0] + [weight] * len(modes)
    return fetch_results(conn, rrf(rankings, weights=weights)[:k])


def lexical_cte(mode: Match, where: str) -> str:
    if mode == "bm25":
        return f"""lex_bm25 AS (
        SELECT chunk_id, row_number() OVER (ORDER BY score DESC, chunk_id) AS rank
        FROM ({bm25_sql(where, "pool")}) s
    )"""
    return f"""lex_{mode} AS (
        SELECT chunk_id, row_number() OVER (ORDER BY score DESC, chunk_id) AS rank FROM (
            SELECT chunk_id, ts_rank_cd(tsv, {TSQUERY[mode]}) AS score FROM chunk
            WHERE tsv @@ {TSQUERY[mode]} AND {where}
            ORDER BY score DESC, chunk_id LIMIT %(pool)s) s
    )"""


def hybrid_sql(where: str, modes: tuple[Match, ...] = LEXICAL_MODES) -> str:
    lexical = ",\n    ".join(lexical_cte(mode, where) for mode in modes)
    union = " UNION ALL ".join(
        f"SELECT *, %(w_lex)s AS weight FROM lex_{mode}" for mode in modes
    )
    return f"""
    WITH vec AS (
        SELECT chunk_id, row_number() OVER (ORDER BY dist, chunk_id) AS rank FROM (
            SELECT chunk_id, embedding <=> %(vec)s AS dist FROM chunk
            WHERE embedding IS NOT NULL AND {where}
            ORDER BY embedding <=> %(vec)s LIMIT %(pool)s) s
    ),
    {lexical},
    fused AS (
        SELECT chunk_id,
               round(sum(weight / (%(rrf_k)s + rank))::numeric, {SCORE_DIGITS}) AS score
        FROM (SELECT *, 1.0 AS weight FROM vec UNION ALL {union}) r
        GROUP BY chunk_id
    )
    SELECT f.chunk_id, f.score::float8, c.origin, c.ref, c.text, c.metadata
    FROM fused f JOIN chunk c USING (chunk_id)
    ORDER BY f.score DESC, f.chunk_id
    LIMIT %(k)s"""


def hybrid_search_sql(
    conn: psycopg.Connection,
    query: str,
    vector: np.ndarray,
    filters: Filters | None = None,
    k: int = 10,
    pool: int = POOL,
    modes: tuple[Match, ...] = LEXICAL_MODES,
    lexical_weight: float | None = None,
) -> list[Result]:
    """One-query version of `hybrid_search`: same rankings, same fusion, in Postgres."""
    where, params = where_clause(filters)
    weight = LEXICAL_WEIGHT if lexical_weight is None else lexical_weight
    params |= {
        "q": query,
        "vec": vector,
        "k": k,
        "pool": pool,
        "rrf_k": RRF_K,
        "w_lex": weight,
    }
    if "bm25" in modes:
        params["bm25_n"], params["bm25_avgdl"] = bm25_stats(conn)
    if "rare" in modes:
        params["q_rare"] = rare_query(conn, query)
    sql = hybrid_sql(where, modes)
    return [Result(*row) for row in conn.execute(sql, params)]
