"""Lexical (full-text) search over chunks, Portuguese configuration (card F2-07, RN-24).

Used by the `retrieve` node through hybrid search (F2-08), next to the vector search. It finds
what vectors blur: acronyms, proper names, regulation numbers, exact terms.

    "any" (default): a chunk matches when it has at least one query word; `ts_rank_cd` then
                     prefers chunks with more of them, close together. Right for questions.
    "all":           every query word must be present (what `websearch_to_tsquery` does alone).
    "rare":          like "any" but only with the rare words (document frequency at most
                     `RARE_MAX_DF`, from `lexeme_stat`): `ts_rank_cd` has no IDF, so in a
                     long question the common words would bury the one that matters.

The query text is always a bound parameter, never glued into SQL. Source: CVM ("Fonte: CVM").
"""

from dataclasses import dataclass
from typing import Literal

import psycopg

from dupla_entrada.rag.filters import Filters, where_clause

Match = Literal["any", "all", "rare"]

RARE_MAX_DF = 0.01  # "rare" keeps lexemes found in at most this share of the chunks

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


def build_sql(match: Match, where: str) -> str:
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
    if match == "rare":
        params["q_rare"] = rare_query(conn, q)
        if not params["q_rare"]:
            return []
    rows = conn.execute(build_sql(match, where), params).fetchall()
    return [Hit(*row) for row in rows]
