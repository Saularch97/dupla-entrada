"""Classifier and routing (card F3-02, E10): offline, scripted LLM."""

import json
from pathlib import Path

from dupla_entrada.evals.routing import accuracy, confusion, matrix_table, sql_free
from dupla_entrada.graph.build import after_classify, build_graph, route
from dupla_entrada.graph.classify import PROMPTS, Classification, classify_node
from dupla_entrada.graph.fake_llm import FakeLLM


def graph_for(reply: dict):
    llm = FakeLLM([reply])
    return build_graph(nodes={"classify": classify_node(llm)}), llm


def visited(graph, question: str) -> list[str]:
    return [
        next(iter(update))
        for update in graph.stream({"question": question}, stream_mode="updates")
    ]


def test_classify_writes_intent_companies_and_years():
    llm = FakeLLM(
        [{"intent": "numeric", "company_texts": ["Vale"], "fiscal_years": [2024]}]
    )
    out = classify_node(llm)({"question": "Lucro da Vale em 2024?"})
    assert (
        out["intent"] == "numeric"
        and out["company_texts"] == ["Vale"]
        and out["fiscal_years"] == [2024]
    )
    assert out["refusal_reason"] is None


def test_refusal_reason_is_kept_only_for_out_of_scope():
    llm = FakeLLM([{"intent": "numeric", "refusal_reason": "quote"}])
    assert classify_node(llm)({"question": "q"})["refusal_reason"] is None
    llm = FakeLLM([{"intent": "out_of_scope", "refusal_reason": "quote"}])
    assert classify_node(llm)({"question": "q"})["refusal_reason"] == "quote"


def test_textual_question_never_visits_a_numeric_node():
    graph, llm = graph_for({"intent": "textual", "company_texts": ["Vale"]})
    path = visited(graph, "O que a Vale comunicou?")
    assert sql_free(path) and "textual_branch" in path and llm.calls == 1


def test_out_of_scope_visits_neither_branch():
    graph, _ = graph_for(
        {"intent": "out_of_scope", "refusal_reason": "investment_advice"}
    )
    path = visited(graph, "Devo comprar?")
    assert path == ["start_turn", "classify", "refuse"]


def test_numeric_question_visits_the_numeric_branch_only():
    graph, _ = graph_for({"intent": "numeric", "company_texts": ["Vale"]})
    path = visited(graph, "Lucro da Vale?")
    assert "plan_metrics" in path and "textual_branch" not in path


def test_routing_functions_are_pure_functions_of_the_label():
    assert after_classify({"intent": "out_of_scope"}) == "refuse"
    assert after_classify({"intent": "mixed"}) == "resolve_company"
    assert route({"intent": "mixed"}) == ["plan_metrics", "textual_branch"]
    assert route({"intent": "textual"}) == ["textual_branch"]


def test_unknown_intent_is_rejected_by_the_schema():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Classification.model_validate({"intent": "banana"})


def test_metrics_and_confusion_matrix():
    pairs = [
        ("numeric", "numeric"),
        ("textual", "mixed"),
        ("mixed", "mixed"),
        ("numeric", "numeric"),
    ]
    assert accuracy(pairs) == 0.75
    assert confusion(pairs)[("textual", "mixed")] == 1
    assert "| textual | 0 | 0 | 1 | 0 |" in matrix_table(pairs)


def test_golden_set_is_80_questions_and_the_test_file_is_frozen():
    import hashlib

    rows = [
        json.loads(x)
        for n in ("dev", "test")
        for x in Path(f"golden/e10_{n}.jsonl").read_text("utf-8").splitlines()
    ]
    assert len(rows) == 80 and len({r["id"] for r in rows}) == 80
    expected = Path("golden/e10_test.sha256").read_text().split()[0]
    assert (
        hashlib.sha256(Path("golden/e10_test.jsonl").read_bytes()).hexdigest()
        == expected
    )


def test_two_prompt_wordings_exist_and_share_the_intent_rules():
    assert set(PROMPTS) == {"v1", "v2"} and all(
        "out_of_scope" in p for p in PROMPTS.values()
    )
