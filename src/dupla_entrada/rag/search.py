"""Search over the indexed documents: hybrid candidates, then rerank (cards F3-05, F3-14).

One implementation for every caller: the graph's textual subgraph uses the two steps separately
(its nodes are `candidates` and `rerank`), and the `search_documents` tool (LangChain and MCP) uses
`search`. Metadata filters are applied inside the search (RN-24), never after it.
"""

import psycopg

from dupla_entrada.rag.embed import Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import Result, hybrid_search_sql
from dupla_entrada.rag.rerank import Reranked, Reranker

CANDIDATES = 20
TOP = 5


def candidates(
    conn: psycopg.Connection,
    embedder: Embedder,
    question: str,
    filters: Filters | None,
    pool: int = CANDIDATES,
) -> list[Result]:
    vector = embedder.encode([question], "query")[0]
    return hybrid_search_sql(conn, question, vector, filters, pool)


def candidates_for_companies(
    conn: psycopg.Connection, embedder: Embedder, question: str, cvm_codes: list[int]
) -> list[Result]:
    """One filtered search per company (a filter holds one company), merged without duplicates.
    With no company the search runs unfiltered."""
    if not cvm_codes:
        return candidates(conn, embedder, question, None)
    seen: set[str] = set()
    merged: list[Result] = []
    for code in cvm_codes:
        for result in candidates(conn, embedder, question, Filters(cvm_code=code)):
            if result.chunk_id not in seen:
                seen.add(result.chunk_id)
                merged.append(result)
    return merged


def search(
    conn: psycopg.Connection,
    embedder: Embedder,
    reranker: Reranker,
    question: str,
    filters: Filters | None,
    top: int = TOP,
) -> list[Reranked]:
    return reranker.rerank(question, candidates(conn, embedder, question, filters), top)
