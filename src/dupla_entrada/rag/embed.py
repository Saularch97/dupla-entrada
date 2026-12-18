"""Hosted embedding models (Voyage AI) and a batch encoder (card F2-06).

The model runs on Voyage's servers, so there is no GPU, no model download and no RAM cost here.
Voyage marks queries and documents with `input_type` (no text prefix like e5 needed). Vectors
come back L2-normalised, so cosine similarity = dot product and the pgvector `<=>` ranking
matches the inner-product ranking.

Source of the data: CVM ("Fonte: CVM").
"""

from dataclasses import dataclass
from typing import Literal

import numpy as np
import voyageai

from dupla_entrada.config import settings

Kind = Literal["query", "document"]

# 1024 fits pgvector's HNSW limit (2000) and is the 4-series default.
DIMENSION = 1024
# Chunks are <= ~500 tokens, so 128 texts is far under Voyage's per-request token caps
# (120K for voyage-4-large, 320K for voyage-4) and its 1000-text limit.
BATCH_SIZE = 128
MAX_RETRIES = 6  # the SDK retries rate limits and 5xx errors with exponential backoff


@dataclass(frozen=True)
class ModelSpec:
    name: str
    dim: int = DIMENSION


VOYAGE_4 = ModelSpec("voyage-4")
VOYAGE_4_LARGE = ModelSpec("voyage-4-large")
VOYAGE_4_LITE = ModelSpec("voyage-4-lite")
MODELS = {m.name: m for m in (VOYAGE_4, VOYAGE_4_LARGE, VOYAGE_4_LITE)}


def batches(items: list[str], size: int) -> list[list[str]]:
    """Split a list into consecutive batches of at most `size` items."""
    return [items[i : i + size] for i in range(0, len(items), size)]


class Embedder:
    """Calls the Voyage API in batches. `total_tokens` counts what was billed."""

    def __init__(self, spec: ModelSpec, batch_size: int = BATCH_SIZE) -> None:
        if settings.voyage_api_key is None:
            raise RuntimeError("VOYAGE_API_KEY is not set (see .env.example)")
        self.spec = spec
        self.batch_size = batch_size
        self.total_tokens = 0
        self._client = voyageai.Client(
            api_key=settings.voyage_api_key.get_secret_value(), max_retries=MAX_RETRIES
        )

    def encode(self, texts: list[str], kind: Kind) -> np.ndarray:
        rows: list[list[float]] = []
        for batch in batches(texts, self.batch_size):
            result = self._client.embed(
                batch,
                model=self.spec.name,
                input_type=kind,
                output_dimension=self.spec.dim,
                truncation=False,  # a text over the model limit must fail, not be cut silently
            )
            self.total_tokens += result.total_tokens
            rows.extend(result.embeddings)
        return np.asarray(rows, dtype=np.float32).reshape(len(texts), self.spec.dim)
