"""Lexical (sparse) search over chunks, Portuguese configuration (card F2-07, RN-24).

Used by the `retrieve` node through hybrid search (F2-08), next to the vector search. It finds
what vectors blur: acronyms, proper names, regulation numbers, exact terms.

    "any" (default): a chunk matches when it has at least one query word; `ts_rank_cd` then
                     prefers chunks with more of them, close together. Right for questions.
    "all":           every query word must be present (what `websearch_to_tsquery` does alone).
    "rare":          like "any" but only with the rare words (document frequency at most
                     `RARE_MAX_DF`, from `lexeme_stat`): `ts_rank_cd` has no IDF, so in a
                     long question the common words would bury the one that matters.
    "bm25":          the "any" candidates, scored with BM25 (IDF, term-frequency saturation and
                     length normalisation) computed in SQL. Used by the app (decision 58).

The query text is always a bound parameter, never glued into SQL. Source: CVM ("Fonte: CVM").
"""

import math
from dataclasses import dataclass
from typing import Literal

import psycopg

from dupla_entrada.rag.filters import Filters, where_clause

Match = Literal["any", "all", "rare", "bm25"]

RARE_MAX_DF = 0.01  # "rare" keeps lexemes found in at most this share of the chunks
BM25_K1 = 1.2  # term-frequency saturation; the textbook value, not tuned
BM25_B = 0.75  # length normalisation; the textbook value, not tuned

# websearch_to_tsquery joins words with `&`; swapping it for `|` gives the "any" behaviour and
# keeps its handling of quotes, `-word` and `or`. Stop words ("de", "o") are already dropped.
TSQUERY = {
    "all": "websearch_to_tsquery('portuguese', %(q)s)",
    "any": "replace(websearch_to_tsquery('portuguese', %(q)s)::text, '&', '|')::tsquery",
    # lexemes already stemmed by `rare_query`, so the 'simple' configuration must not stem again
    "rare": "to_tsquery('simple', %(q_rare)s)",
}


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    score: float
    origin: str
    ref: str
    text: str
    metadata: dict


def rare_query(conn: psycopg.Connection, q: str, max_df: float | None = None) -> str:
    """The rare lexemes of `q` as an OR-ed `tsquery` string; empty when none is rare enough.

    `max_df` defaults to the module's `RARE_MAX_DF`, read at call time so a tuning script can
    change it.
    """
    max_df = RARE_MAX_DF if max_df is None else max_df
    rows = conn.execute(
        """SELECT t.lexeme
           FROM unnest(tsvector_to_array(to_tsvector('portuguese', %(q)s))) AS t(lexeme)
           LEFT JOIN lexeme_stat s ON s.lexeme = t.lexeme
           WHERE coalesce(s.ndoc, 0) <= %(max_df)s * (SELECT count(*) FROM chunk)
           ORDER BY t.lexeme""",
        {"q": q, "max_df": max_df},
    ).fetchall()
    quoted = (
        "'" + lex.replace("\\", "\\\\").replace("'", "''") + "'" for (lex,) in rows
    )
    return " | ".join(quoted)


def bm25_idf(n: int, df: int) -> float:
    """Pure. The Lucene form of IDF: never negative, and higher for rarer words."""
    return math.log(1 + (n - df + 0.5) / (df + 0.5))


def bm25_term(
    tf: int, dl: float, avgdl: float, k1: float = BM25_K1, b: float = BM25_B
) -> float:
    """Pure. The weight of one query word in one chunk, before IDF. The SQL does the same."""
    return tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / avgdl))


_corpus_stats: dict[str, tuple[int, float]] = {}


def bm25_stats(conn: psycopg.Connection) -> tuple[int, float]:
    """(number of chunks, average length in words). Read once per database: it scans `chunk`."""
    key = conn.info.dsn
    if key not in _corpus_stats:
        n, avgdl = conn.execute(
            """SELECT count(*), avg((SELECT sum(cardinality(u.positions)) FROM unnest(tsv) u))::float8
               FROM chunk"""
        ).fetchone()
        if not n:
            return 0, 1.0  # nothing indexed yet: do not remember that
        _corpus_stats[key] = (n, avgdl)
    return _corpus_stats[key]


def bm25_sql(where: str, limit: str = "k") -> str:
    """Candidates come from the GIN index (any query word); BM25 orders them.

    Document frequencies come from `lexeme_stat` (a snapshot: refresh it after indexing).
    """
    return f"""
        WITH terms AS (
            SELECT t.lexeme,
                   ln(1 + (%(bm25_n)s - coalesce(s.ndoc, 0) + 0.5) / (coalesce(s.ndoc, 0) + 0.5)) AS idf
            FROM unnest(tsvector_to_array(to_tsvector('portuguese', %(q)s))) AS t(lexeme)
            LEFT JOIN lexeme_stat s USING (lexeme)
        )
        SELECT c.chunk_id, sc.score, c.origin, c.ref, c.text, c.metadata
        FROM chunk c
        CROSS JOIN LATERAL (
            SELECT sum(terms.idf * cardinality(u.positions) * ({BM25_K1} + 1)
                       / (cardinality(u.positions)
                          + {BM25_K1} * (1 - {BM25_B} + {BM25_B} * d.dl / %(bm25_avgdl)s))) AS score
            FROM unnest(c.tsv) u
            JOIN terms USING (lexeme),
            LATERAL (SELECT sum(cardinality(positions)) AS dl FROM unnest(c.tsv)) d
        ) sc
        WHERE c.tsv @@ {TSQUERY["any"]} AND {where}
        ORDER BY sc.score DESC, c.chunk_id
        LIMIT %({limit})s"""


def build_sql(match: Match, where: str) -> str:
    if match == "bm25":
        return bm25_sql(where)
    return f"""
        WITH q AS (SELECT {TSQUERY[match]} AS query)
        SELECT chunk_id, ts_rank_cd(tsv, q.query) AS score, origin, ref, text, metadata
        FROM chunk, q
        WHERE tsv @@ q.query AND {where}
        ORDER BY score DESC, chunk_id
        LIMIT %(k)s"""


def lexical_search(
    conn: psycopg.Connection,
    q: str,
    filters: Filters | None = None,
    k: int = 10,
    match: Match = "any",
) -> list[Hit]:
    """Top-k chunks by `ts_rank_cd`. A query with only stop words returns an empty list."""

    where, params = where_clause(filters)
    params |= {"q": q, "k": k}
    if match == "bm25":
        params["bm25_n"], params["bm25_avgdl"] = bm25_stats(conn)
    if match == "rare":
        params["q_rare"] = rare_query(conn, q)
        if not params["q_rare"]:
            return []
    rows = conn.execute(build_sql(match, where), params).fetchall()
    return [Hit(*row) for row in rows]
