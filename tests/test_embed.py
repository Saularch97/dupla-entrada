"""Tests for the Voyage embedder (F2-06): batching and wiring, with a fake client (no network)."""

from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import SecretStr

from dupla_entrada.rag import embed
from dupla_entrada.rag.embed import VOYAGE_4, Embedder, ModelSpec, batches


def test_batches_splits_in_order_with_a_short_last_batch():
    assert batches(list("abcde"), 2) == [["a", "b"], ["c", "d"], ["e"]]


def test_batches_empty_and_exact_multiple():
    assert batches([], 3) == []
    assert batches(["a", "b"], 2) == [["a", "b"]]


class FakeClient:
    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.calls: list[dict] = []

    def embed(self, texts, model, input_type, output_dimension, truncation):
        self.calls.append(
            {
                "n": len(texts),
                "model": model,
                "input_type": input_type,
                "dim": output_dimension,
                "truncation": truncation,
            }
        )
        return SimpleNamespace(
            embeddings=[[1.0] + [0.0] * (self.dim - 1) for _ in texts],
            total_tokens=10 * len(texts),
        )


@pytest.fixture
def embedder(monkeypatch):
    monkeypatch.setattr(embed.settings, "voyage_api_key", SecretStr("test-key"))
    monkeypatch.setattr(embed.voyageai, "Client", lambda **kw: FakeClient(4))
    return Embedder(ModelSpec("voyage-4", 4), batch_size=2)


def test_encode_batches_requests_and_keeps_row_order_and_shape(embedder):
    out = embedder.encode(["a", "b", "c", "d", "e"], "document")
    assert out.shape == (5, 4)
    assert out.dtype == np.float32
    assert [c["n"] for c in embedder._client.calls] == [2, 2, 1]


def test_encode_passes_model_input_type_and_dimension(embedder):
    embedder.encode(["a"], "query")
    call = embedder._client.calls[0]
    assert call == {
        "n": 1,
        "model": "voyage-4",
        "input_type": "query",
        "dim": 4,
        "truncation": False,
    }


def test_total_tokens_accumulates_across_batches(embedder):
    embedder.encode(["a", "b", "c"], "document")
    assert embedder.total_tokens == 30


def test_encode_empty_list_makes_no_request(embedder):
    assert embedder.encode([], "document").shape == (0, 4)
    assert embedder._client.calls == []


def test_missing_key_is_an_explicit_error(monkeypatch):
    monkeypatch.setattr(embed.settings, "voyage_api_key", None)
    with pytest.raises(RuntimeError, match="VOYAGE_API_KEY"):
        Embedder(VOYAGE_4)


def test_default_dimension_fits_pgvector_hnsw_limit():
    assert VOYAGE_4.dim == 1024
    assert VOYAGE_4.dim <= 2000
