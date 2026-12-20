"""Lexical (full-text) search over chunks, Portuguese configuration (card F2-07, RN-24).

Used by the `retrieve` node through hybrid search (F2-08), next to the vector search. It finds
what vectors blur: acronyms, proper names, regulation numbers, exact terms.

    "any" (default): a chunk matches when it has at least one query word; `ts_rank_cd` then
                     prefers chunks with more of them, close together. Right for questions.
    "all":           every query word must be present (what `websearch_to_tsquery` does alone).

The query text is always a bound parameter, never glued into SQL. Source: CVM ("Fonte: CVM").
"""

import json
from dataclasses import dataclass
from typing import Literal

import psycopg

Match = Literal["any", "all"]

# websearch_to_tsquery joins words with `&`; swapping it for `|` gives the "any" behaviour and
# keeps its handling of quotes, `-word` and `or`. Stop words ("de", "o") are already dropped.
TSQUERY = {
    "all": "websearch_to_tsquery('portuguese', %(q)s)",
    "any": "replace(websearch_to_tsquery('portuguese', %(q)s)::text, '&', '|')::tsquery",
}


@dataclass(frozen=True)
class Filters:
    """Equality filters on chunk metadata (RN-23). `None` means no filter."""

    cvm_code: int | None = None
    category: str | None = None

    def as_json(self) -> dict[str, int | str]:
        return {
            key: value
            for key, value in (
                ("cvm_code", self.cvm_code),
                ("category", self.category),
            )
            if value is not None
        }


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    score: float
    origin: str
    ref: str
    text: str
    metadata: dict


def build_sql(match: Match) -> str:
    return f"""
        WITH q AS (SELECT {TSQUERY[match]} AS query)
        SELECT chunk_id, ts_rank_cd(tsv, q.query) AS score, origin, ref, text, metadata
        FROM chunk, q
        WHERE tsv @@ q.query AND metadata @> %(filters)s::jsonb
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

    params = {
        "q": q,
        "k": k,
        "filters": json.dumps((filters or Filters()).as_json()),
    }
    rows = conn.execute(build_sql(match), params).fetchall()
    return [Hit(*row) for row in rows]
