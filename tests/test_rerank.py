"""Tests for rag/rerank.py (card F2-09). No network: a fake client."""

from dataclasses import dataclass

from dupla_entrada.rag.hybrid import Result
from dupla_entrada.rag.rerank import BATCH_SIZE, Reranker, batches, order


@dataclass
class Item:
    index: int
    relevance_score: float


@dataclass
class Response:
    results: list[Item]
    total_tokens: int


class FakeClient:
    """Scores a document by how many query words it contains."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def rerank(self, query: str, documents: list[str], model: str, **kwargs):
        assert kwargs["truncation"] is False
        self.calls.append(documents)
        words = query.split()
        items = [
            Item(i, float(sum(w in d for w in words))) for i, d in enumerate(documents)
        ]
        return Response(items, total_tokens=10 * len(documents))


def result(cid: str, text: str) -> Result:
    return Result(cid, 0.0, "ipe:1", "p", text, {})


# --- pure ---------------------------------------------------------------------------


def test_batches_cover_everything_in_order():
    parts = batches(5, 2)
    assert [list(p) for p in parts] == [[0, 1], [2, 3], [4]]
    assert batches(0, 2) == []


def test_order_best_first_and_ties_keep_the_hybrid_order():
    assert order([0.1, 0.9, 0.9, 0.5]) == [1, 2, 3, 0]


# --- with a fake client -------------------------------------------------------------


def candidates() -> list[Result]:
    return [
        result("a", "nada a ver"),
        result("b", "dividendos"),
        result("c", "dividendos e recompra"),
    ]


def test_rerank_orders_by_score_and_records_the_old_rank():
    out = Reranker(client=FakeClient()).rerank("dividendos recompra", candidates(), 2)
    assert [r.result.chunk_id for r in out] == ["c", "b"]
    assert [r.prior_rank for r in out] == [3, 2]
    assert out[0].score > out[1].score


def test_top_larger_than_candidates_returns_all():
    out = Reranker(client=FakeClient()).rerank("dividendos", candidates(), 10)
    assert len(out) == 3


def test_empty_candidates_make_no_api_call():
    client = FakeClient()
    assert Reranker(client=client).rerank("x", [], 5) == []
    assert client.calls == []


def test_a_pair_is_scored_once_per_query():
    client = FakeClient()
    reranker = Reranker(client=client)
    reranker.rerank("dividendos", candidates(), 3)
    reranker.rerank("dividendos", candidates(), 3)
    assert len(client.calls) == 1
    assert reranker.total_tokens == 30  # the second call was free


def test_only_the_new_pairs_are_sent():
    client = FakeClient()
    reranker = Reranker(client=client)
    reranker.rerank("dividendos", candidates()[:2], 3)
    reranker.rerank("dividendos", candidates(), 3)
    assert client.calls[1] == ["dividendos e recompra"]


def test_another_query_is_a_cache_miss():
    client = FakeClient()
    reranker = Reranker(client=client)
    reranker.rerank("dividendos", candidates(), 3)
    reranker.rerank("recompra", candidates(), 3)
    assert len(client.calls) == 2


def test_many_candidates_are_split_into_batches():
    client = FakeClient()
    many = [result(f"c{i}", f"texto {i}") for i in range(BATCH_SIZE + 1)]
    Reranker(client=client).rerank("texto", many, 5)
    assert [len(c) for c in client.calls] == [BATCH_SIZE, 1]
