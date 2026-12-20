"""Cross-encoder reranking of the hybrid candidates (card F2-09, RN-24).

Hybrid search (F2-08) returns about 20 candidates; the reranker reads each (query, chunk) pair
together and scores it, and `retrieve` keeps the top 5. A bi-encoder (the embeddings) encodes
query and chunk separately, so it can search 74K chunks with an index; a cross-encoder needs one
forward pass per pair, so it can only reorder a short list (see `reports/rerank.md`).

The model runs on Voyage's servers (like the embeddings, decision 28). Scores are cached per
(model, query, chunk id): a pair is scored once. Source: CVM ("Fonte: CVM").
"""

from dataclasses import dataclass
from typing import Protocol

import voyageai

from dupla_entrada.config import settings
from dupla_entrada.rag.hybrid import Result

MODEL = "rerank-2.5"
BATCH_SIZE = 100  # documents per API call; 20 candidates fit in one
MAX_RETRIES = 6


@dataclass(frozen=True)
class Reranked:
    result: Result
    score: float  # the reranker's relevance score, comparable only within one query
    prior_rank: int  # position in the hybrid list, from 1


class _Item(Protocol):
    index: int
    relevance_score: float


class _Response(Protocol):
    results: list[_Item]
    total_tokens: int


class RerankClient(Protocol):
    def rerank(
        self, query: str, documents: list[str], model: str, **kwargs: object
    ) -> _Response: ...


def batches(n: int, size: int) -> list[range]:
    """Index ranges of consecutive batches of at most `size` items."""
    return [range(i, min(i + size, n)) for i in range(0, n, size)]


def order(scores: list[float]) -> list[int]:
    """Indexes by score, best first; equal scores keep their hybrid order."""
    return sorted(range(len(scores)), key=lambda i: (-scores[i], i))


class Reranker:
    """Scores (query, chunk) pairs. `total_tokens` counts what was billed (cache hits are free)."""

    def __init__(self, model: str = MODEL, client: RerankClient | None = None) -> None:
        if client is None:
            if settings.voyage_api_key is None:
                raise RuntimeError("VOYAGE_API_KEY is not set (see .env.example)")
            client = voyageai.Client(
                api_key=settings.voyage_api_key.get_secret_value(),
                max_retries=MAX_RETRIES,
            )
        self.model = model
        self.total_tokens = 0
        self.api_calls = 0
        self._client = client
        self._cache: dict[tuple[str, str, str], float] = {}

    def _score_missing(self, query: str, missing: list[Result]) -> None:
        for batch in batches(len(missing), BATCH_SIZE):
            chunk = [missing[i] for i in batch]
            response = self._client.rerank(
                query,
                [r.text for r in chunk],
                model=self.model,
                truncation=False,  # a text over the model limit must fail, not be cut
            )
            self.api_calls += 1
            self.total_tokens += response.total_tokens
            for item in response.results:
                self._cache[(self.model, query, chunk[item.index].chunk_id)] = (
                    item.relevance_score
                )

    def rerank(
        self, query: str, candidates: list[Result], top: int = 5
    ) -> list[Reranked]:
        """The `top` best candidates by cross-encoder score, best first."""
        missing = [
            r for r in candidates if (self.model, query, r.chunk_id) not in self._cache
        ]
        if missing:
            self._score_missing(query, missing)
        scores = [self._cache[(self.model, query, r.chunk_id)] for r in candidates]
        return [Reranked(candidates[i], scores[i], i + 1) for i in order(scores)[:top]]
