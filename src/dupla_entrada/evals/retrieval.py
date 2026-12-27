"""E6: retrieval evaluation (card F2-10). Metrics are pure; the runner needs a database.

Two kinds of question (spec E6):
    metadata  "fatos relevantes da X em março de 2025" -> the set of catalog documents
              (ground truth from the catalog, built by `scripts/build_e6_metadata.py`)
    content   a question about one document, with a regex that the answering passage must match
              (labelled by hand, `golden/e6_content_*.jsonl`)

Four systems, all returning a ranked list of 20 chunks:
    vector | lexical | hybrid (RRF) | rerank (hybrid top-20 reordered by the cross-encoder)

This module does not import `metrics/`: the numbers of the numeric evals are not involved.
Source: CVM ("Fonte: CVM").
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import psycopg

from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import (
    Result,
    fetch_results,
    hybrid_search_sql,
    vector_search,
)
from dupla_entrada.rag.lexical import lexical_search
from dupla_entrada.rag.rerank import Reranker

System = Literal["vector", "lexical", "hybrid", "rerank", "vector_rerank"]
SYSTEMS: tuple[System, ...] = ("vector", "lexical", "hybrid", "rerank", "vector_rerank")
Level = Literal["passage", "document", "answer"]
DEPTH = 20  # candidates per question; the reranker keeps the order of these 20


# --- pure metrics ---------------------------------------------------------------


def first_rank(
    results: Sequence[Result], is_relevant: Callable[[Result], bool]
) -> int | None:
    """1-based rank of the first relevant result, or None."""
    for rank, result in enumerate(results, start=1):
        if is_relevant(result):
            return rank
    return None


def hit_at(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def reciprocal_rank(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / rank


def precision_at(
    results: Sequence[Result], is_relevant: Callable[[Result], bool], k: int
) -> float:
    """Share of the first k results that are relevant (0 when there are none)."""
    top = results[:k]
    return sum(map(is_relevant, top)) / len(top) if top else 0.0


@dataclass(frozen=True)
class ContentQuestion:
    id: str
    query: str
    sequence_no: int
    cvm_code: int
    category: str
    answer_regex: str

    @property
    def origin(self) -> str:
        return f"ipe:{self.sequence_no}"

    def is_passage(self, result: Result) -> bool:
        """The right document AND a passage that contains the answer."""
        return result.origin == self.origin and bool(
            re.search(self.answer_regex, result.text, re.IGNORECASE)
        )

    def is_document(self, result: Result) -> bool:
        return result.origin == self.origin

    def is_answer(self, result: Result) -> bool:
        """Lenient: any chunk of the same company that contains the answer.

        Counts the same text found in a sibling document (an older bylaws version, a
        re-delivery). Looser than `is_passage`, so reported next to it, never instead.
        """
        return result.metadata.get("cvm_code") == self.cvm_code and bool(
            re.search(self.answer_regex, result.text, re.IGNORECASE)
        )


def summarise(ranks: list[int | None]) -> dict[str, float]:
    n = len(ranks)
    return {
        "hit@1": sum(hit_at(r, 1) for r in ranks) / n,
        "hit@5": sum(hit_at(r, 5) for r in ranks) / n,
        "hit@20": sum(hit_at(r, 20) for r in ranks) / n,
        "mrr": sum(reciprocal_rank(r) for r in ranks) / n,
    }


# --- systems ----------------------------------------------------------------------


def run_system(
    system: System,
    conn: psycopg.Connection,
    reranker: Reranker | None,
    query: str,
    vector: np.ndarray,
    filters: Filters | None,
    depth: int = DEPTH,
    lexical_weight: float | None = None,
) -> list[Result]:
    """The ranked list one system returns for one question.

    `rerank` reorders the hybrid candidates, `vector_rerank` the vector-only ones.
    """
    if system in ("vector", "vector_rerank"):
        ids = vector_search(conn, vector, filters, depth)
        found = fetch_results(conn, [(cid, 0.0) for cid in ids])
        if system == "vector":
            return found
        if reranker is None:
            raise ValueError("system 'vector_rerank' needs a Reranker")
        return [r.result for r in reranker.rerank(query, found, depth)]
    if system == "lexical":
        hits = lexical_search(conn, query, filters, depth, "bm25")
        return [
            Result(h.chunk_id, h.score, h.origin, h.ref, h.text, h.metadata)
            for h in hits
        ]
    hybrid = hybrid_search_sql(
        conn, query, vector, filters, depth, lexical_weight=lexical_weight
    )
    if system == "hybrid":
        return hybrid
    if reranker is None:
        raise ValueError("system 'rerank' needs a Reranker")
    return [r.result for r in reranker.rerank(query, hybrid, depth)]


def content_ranks(
    questions: list[ContentQuestion],
    vectors: np.ndarray,
    system: System,
    conn: psycopg.Connection,
    reranker: Reranker | None,
    company_filter: bool,
    level: Level = "passage",
    lexical_weight: float | None = None,
) -> list[int | None]:
    """Rank of the first relevant chunk for each question, at the given level."""
    ranks = []
    for question, vector in zip(questions, vectors, strict=True):
        filters = Filters(cvm_code=question.cvm_code) if company_filter else None
        results = run_system(
            system,
            conn,
            reranker,
            question.query,
            vector,
            filters,
            lexical_weight=lexical_weight,
        )
        relevant = {
            "passage": question.is_passage,
            "document": question.is_document,
            "answer": question.is_answer,
        }[level]
        ranks.append(first_rank(results, relevant))
    return ranks


__all__ = [
    "DEPTH",
    "SYSTEMS",
    "ContentQuestion",
    "content_ranks",
    "first_rank",
    "hit_at",
    "precision_at",
    "reciprocal_rank",
    "run_system",
    "summarise",
]
