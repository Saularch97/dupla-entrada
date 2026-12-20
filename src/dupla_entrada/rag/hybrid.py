"""Vector search and hybrid search (vector + lexical fused with RRF) (card F2-08, RN-24).

Used by the `retrieve` node. Three rankings are fused: the vector one, the lexical one with
`any` words and the lexical one with `all` words (a chunk with every word gets lexical credit
twice, which is what an exact term such as "Resolução CVM 44" needs, see decision 30/31).

Two implementations of the same thing, so each can check the other:
    `hybrid_search`      three queries + `rrf` in plain Python
    `hybrid_search_sql`  one SQL query with CTEs

RRF fuses ranks, not scores: cosine distance and `ts_rank_cd` live on different scales.
`configure_session` must run on a connection before any vector query (HNSW settings).
Source: CVM ("Fonte: CVM").
"""

from dataclasses import dataclass

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from dupla_entrada.rag.filters import Filters, where_clause
from dupla_entrada.rag.lexical import TSQUERY, lexical_search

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


def rrf(rankings: list[list[str]], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion: score(d) = sum over rankings of 1 / (k + rank), rank from 1.

    A document missing from a ranking adds nothing for it. Ties are broken by id, so the
    result is deterministic.
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + position)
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
) -> list[Result]:
    """Plain-Python version: three rankings, then `rrf`."""
    rankings = [
        vector_search(conn, vector, filters, pool),
        [h.chunk_id for h in lexical_search(conn, query, filters, pool, "any")],
        [h.chunk_id for h in lexical_search(conn, query, filters, pool, "all")],
    ]
    return fetch_results(conn, rrf(rankings)[:k])


def hybrid_sql(where: str) -> str:
    return f"""
    WITH q AS (
        SELECT {TSQUERY["any"]} AS qany, {TSQUERY["all"]} AS qall
    ),
    vec AS (
        SELECT chunk_id, row_number() OVER (ORDER BY dist, chunk_id) AS rank FROM (
            SELECT chunk_id, embedding <=> %(vec)s AS dist FROM chunk
            WHERE embedding IS NOT NULL AND {where}
            ORDER BY embedding <=> %(vec)s LIMIT %(pool)s) s
    ),
    lex_any AS (
        SELECT chunk_id, row_number() OVER (ORDER BY score DESC, chunk_id) AS rank FROM (
            SELECT chunk_id, ts_rank_cd(tsv, q.qany) AS score FROM chunk, q
            WHERE tsv @@ q.qany AND {where}
            ORDER BY score DESC, chunk_id LIMIT %(pool)s) s
    ),
    lex_all AS (
        SELECT chunk_id, row_number() OVER (ORDER BY score DESC, chunk_id) AS rank FROM (
            SELECT chunk_id, ts_rank_cd(tsv, q.qall) AS score FROM chunk, q
            WHERE tsv @@ q.qall AND {where}
            ORDER BY score DESC, chunk_id LIMIT %(pool)s) s
    ),
    fused AS (
        SELECT chunk_id,
               round(sum(1.0 / (%(rrf_k)s + rank))::numeric, {SCORE_DIGITS}) AS score
        FROM (SELECT * FROM vec UNION ALL SELECT * FROM lex_any
              UNION ALL SELECT * FROM lex_all) r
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
) -> list[Result]:
    """One-query version of `hybrid_search`: same rankings, same fusion, in Postgres."""
    where, params = where_clause(filters)
    params |= {"q": query, "vec": vector, "k": k, "pool": pool, "rrf_k": RRF_K}
    return [Result(*row) for row in conn.execute(hybrid_sql(where), params)]
