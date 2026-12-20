"""Tests for evals/retrieval.py, the E6 golden files, and the weighted RRF (card F2-10)."""

import ast
import hashlib
import json
from datetime import date
from pathlib import Path

import pytest

from dupla_entrada.evals.retrieval import (
    ContentQuestion,
    first_rank,
    hit_at,
    precision_at,
    reciprocal_rank,
    summarise,
)
from dupla_entrada.rag.filters import Filters, where_clause
from dupla_entrada.rag.hybrid import Result, rrf

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "golden"


def result(origin: str, text: str = "", cvm_code: int = 1) -> Result:
    return Result(f"{origin}-{text}", 0.0, origin, "p", text, {"cvm_code": cvm_code})


# --- pure metrics ---------------------------------------------------------------


def test_first_rank_is_one_based_and_none_when_absent():
    results = [result("a"), result("b"), result("c")]
    assert first_rank(results, lambda r: r.origin == "b") == 2
    assert first_rank(results, lambda r: r.origin == "z") is None


def test_hit_at_and_reciprocal_rank():
    assert hit_at(5, 5) and not hit_at(6, 5) and not hit_at(None, 20)
    assert reciprocal_rank(4) == 0.25
    assert reciprocal_rank(None) == 0.0


def test_precision_at_k_counts_only_the_first_k():
    results = [result("a"), result("b"), result("a"), result("a")]
    assert precision_at(results, lambda r: r.origin == "a", 2) == 0.5
    assert precision_at([], lambda r: True, 5) == 0.0


def test_summarise_known_ranks():
    s = summarise([1, 5, 6, None])
    assert s["hit@1"] == 0.25
    assert s["hit@5"] == 0.5
    assert s["hit@20"] == 0.75
    assert s["mrr"] == pytest.approx((1 + 0.2 + 1 / 6 + 0) / 4)


def question() -> ContentQuestion:
    return ContentQuestion(
        "c1", "q", 10, 1, "Estatuto Social", r"capital social é de R\$ 24"
    )


def test_passage_needs_right_document_and_the_answer():
    q = question()
    assert q.is_passage(result("ipe:10", "O CAPITAL SOCIAL É DE R$ 24 bilhões"))
    assert not q.is_passage(result("ipe:10", "outro trecho"))  # right doc, no answer
    assert not q.is_passage(
        result("ipe:11", "capital social é de R$ 24")
    )  # answer, wrong doc


def test_document_level_ignores_the_text():
    assert question().is_document(result("ipe:10", "qualquer coisa"))


def test_lenient_answer_accepts_a_sibling_document_of_the_same_company_only():
    q = question()
    sibling = result("ipe:11", "capital social é de R$ 24", cvm_code=1)
    stranger = result("ipe:12", "capital social é de R$ 24", cvm_code=2)
    assert q.is_answer(sibling)
    assert not q.is_answer(stranger)


# --- weighted RRF -----------------------------------------------------------------


def test_weight_lowers_a_rankings_influence():
    rankings = [["a", "b"], ["b", "a"]]
    assert [c for c, _ in rrf(rankings, weights=[1.0, 1.0])] == [
        "a",
        "b",
    ]  # tie, id order
    assert [c for c, _ in rrf(rankings, weights=[1.0, 0.5])] == ["a", "b"]
    assert [c for c, _ in rrf(rankings, weights=[0.5, 1.0])] == ["b", "a"]


def test_weighted_score_is_weight_over_k_plus_rank():
    assert dict(rrf([["a"]], k=60, weights=[0.5]))["a"] == pytest.approx(0.5 / 61)


def test_one_weight_per_ranking():
    with pytest.raises(ValueError):
        rrf([["a"], ["b"]], weights=[1.0])


def test_low_weight_keeps_a_lexical_only_chunk_below_the_vector_top():
    vector = [f"v{i}" for i in range(1, 11)]
    fused = [c for c, _ in rrf([vector, ["lex"]], weights=[1.0, 0.5])]
    assert fused.index("lex") > 5  # it can still reach the reranker's candidate list


# --- delivery-date filter -----------------------------------------------------------


def test_delivery_range_uses_bound_parameters():
    where, params = where_clause(
        Filters(delivered_from=date(2025, 3, 1), delivered_to=date(2025, 3, 31))
    )
    assert "delivered_at" in where and "%(d_from)s" in where and "%(d_to)s" in where
    assert params["d_from"] == date(2025, 3, 1)
    assert "2025" not in where


# --- golden files ---------------------------------------------------------------------


def read(name: str) -> list[dict]:
    return [json.loads(x) for x in (GOLDEN / name).read_text("utf-8").splitlines()]


def test_frozen_test_files_have_not_changed():
    """If this fails someone edited or rebuilt a test file: never tune while looking at test."""
    for name in ("e6_content_test", "e6_metadata_test"):
        expected = (GOLDEN / f"{name}.sha256").read_text().split()[0]
        assert (
            hashlib.sha256((GOLDEN / f"{name}.jsonl").read_bytes()).hexdigest()
            == expected
        )


def test_dev_and_test_share_no_company_and_no_document():
    for kind in ("content", "metadata"):
        dev, test = read(f"e6_{kind}_dev.jsonl"), read(f"e6_{kind}_test.jsonl")
        assert {q["cvm_code"] for q in dev}.isdisjoint({q["cvm_code"] for q in test}), (
            kind
        )
    dev_docs = {q["sequence_no"] for q in read("e6_content_dev.jsonl")}
    test_docs = {q["sequence_no"] for q in read("e6_content_test.jsonl")}
    assert dev_docs.isdisjoint(test_docs)


def test_content_questions_are_well_formed():
    import re

    questions = read("e6_content_dev.jsonl") + read("e6_content_test.jsonl")
    assert len(questions) == 60
    assert len({q["id"] for q in questions}) == 60
    for q in questions:
        re.compile(q["answer_regex"])  # a broken pattern would silently never match
        assert q["query"].endswith("?")


def test_metadata_questions_have_a_non_empty_ground_truth_and_a_valid_month():
    for q in read("e6_metadata_dev.jsonl") + read("e6_metadata_test.jsonl"):
        assert q["relevant"] and all(r.startswith("ipe:") for r in q["relevant"])
        start, end = (
            date.fromisoformat(q["delivered_from"]),
            date.fromisoformat(q["delivered_to"]),
        )
        assert start.day == 1 and start.month == end.month and end > start


def test_e6_runner_does_not_import_the_numeric_metrics():
    """Ground truth must not depend on the code under test (a method bug if it does)."""
    tree = ast.parse((ROOT / "src/dupla_entrada/evals/retrieval.py").read_text("utf-8"))
    imported = [
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    ]
    assert not [m for m in imported if m.startswith("dupla_entrada.metrics")]
