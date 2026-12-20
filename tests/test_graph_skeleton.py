"""Graph skeleton with stubs (card F3-01): topology only, no database, no network."""

import pytest

from dupla_entrada.graph.build import after_verify, build_graph, mermaid
from dupla_entrada.graph.fake_llm import FakeLLM


def run(question: str, intents: list[str], **kw):
    llm = FakeLLM(intents)
    out = build_graph(llm, **kw).invoke({"question": question})
    return out, llm


def test_numeric_question_runs_end_to_end_with_stubs():
    out, llm = run("Qual o lucro da Petrobras?", ["numeric"])
    assert out["intent"] == "numeric"
    assert [r["request"]["metric"] for r in out["numeric_results"]] == [
        "net_income",
        "equity",
    ]
    assert "evidence" not in out  # the textual branch did not run
    assert out["answer"].endswith("Fonte: CVM")
    assert llm.calls == 1 and llm.unused == 0


def test_textual_question_skips_the_numeric_branch():
    out, _ = run("O que disse o fato relevante?", ["textual"])
    assert out["evidence"][0]["chunk_id"] == "stub"
    assert (
        out["numeric_results"] == [] and "plan" not in out
    )  # reducer keys start empty


def test_mixed_question_runs_both_branches_and_synthesizes_once():
    out, _ = run("Por que o lucro caiu?", ["mixed"])
    assert len(out["numeric_results"]) == 2 and out["evidence"]
    assert out["synth_attempts"] == 1  # both lanes are the same length


def test_send_results_are_merged_by_the_reducer():
    out, _ = run("q", ["numeric"])
    assert {r["request"]["metric"] for r in out["numeric_results"]} == {
        "net_income",
        "equity",
    }


def test_out_of_scope_goes_straight_to_refuse():
    out, _ = run("Devo comprar PETR4?", ["out_of_scope"])
    assert out["status"] == "refused" and "entities" not in out


def test_unknown_intent_from_the_llm_fails_loudly():
    with pytest.raises(ValueError, match="unknown intent"):
        run("q", ["banana"])


def test_the_fake_llm_fails_when_called_more_than_scripted():
    llm = FakeLLM([])
    with pytest.raises(AssertionError, match="exhausted"):
        llm.invoke("hello")


def test_failed_verification_retries_synthesize_once_then_responds():
    verdicts = iter([{"ok": False, "reason": "x"}, {"ok": False, "reason": "x"}])
    out, _ = run("q", ["numeric"], verify_fn=lambda s: next(verdicts))
    assert out["synth_attempts"] == 2  # first + one retry, then respond anyway
    assert out["draft"] == "STUB draft 2"


def test_verification_that_passes_the_second_time_stops_the_loop():
    verdicts = iter([{"ok": False, "reason": "x"}, {"ok": True, "reason": ""}])
    out, _ = run("q", ["numeric"], verify_fn=lambda s: next(verdicts))
    assert out["synth_attempts"] == 2


def test_after_verify_routing_is_bounded():
    assert (
        after_verify({"verdict": {"ok": True, "reason": ""}, "synth_attempts": 1})
        == "respond"
    )
    bad = {"ok": False, "reason": "x"}
    assert after_verify({"verdict": bad, "synth_attempts": 1}) == "synthesize"
    assert after_verify({"verdict": bad, "synth_attempts": 2}) == "respond"


def test_mermaid_comes_from_the_graph_and_lists_every_node():
    diagram = mermaid()
    for node in (
        "classify",
        "resolve_company",
        "plan_metrics",
        "get_metric",
        "textual_branch",
        "synthesize",
        "verify",
        "respond",
    ):
        assert node in diagram
