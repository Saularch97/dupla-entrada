"""The Jev gate (graph/gate.py): offline, fake HTTP transport and scripted LLM."""

import json
import threading
from pathlib import Path

import httpx
import pytest
from build_e10_hard import build

from dupla_entrada.evals.routing import (
    brier,
    false_refusals,
    percentile,
    refusal_recall,
)
from dupla_entrada.graph.classify import Classification, classify_node, user_text
from dupla_entrada.graph.classify_labels import INTENTS, REASONS
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.gate import (
    DIRECT_URL,
    GATEWAY_URL,
    GateDecision,
    JevClient,
    make_gate,
    run_gated,
    should_refuse,
)

REFUSE = GateDecision("out_of_scope", 0.97, "quote")
BODY = {
    "answers": {
        "intent": {"choice": "out_of_scope", "probabilities": {"out_of_scope": 0.97}},
        "reason": {"choice": "quote"},
    }
}


def blocked_until(event: threading.Event, value):
    def call(*_):
        assert event.wait(5)
        return value

    return call


def test_client_sends_the_choice_questions_and_reads_the_probability():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=BODY)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert JevClient("https://x.test", "m", "k", client)("cotação?") == REFUSE
    assert seen["auth"] == "Bearer k" and seen["body"]["state"] == "cotação?"
    assert set(seen["body"]["questions"]["intent"]["criteria"]) == set(INTENTS)


def test_labels_match_the_classifier_schema():
    schema = Classification.model_json_schema()["properties"]
    assert set(INTENTS) == set(schema["intent"]["enum"])
    assert set(REASONS) == set(schema["refusal_reason"]["anyOf"][0]["enum"])


def test_provider_choice():
    assert make_gate(None, None) is None
    assert make_gate("t", "g").url == DIRECT_URL
    assert make_gate(None, "g").url == GATEWAY_URL


@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        (REFUSE, True),
        (GateDecision("out_of_scope", 0.89, "other"), False),
        (GateDecision("numeric", 0.95, "other"), False),
    ],
)
def test_only_a_confident_out_of_scope_refuses(decision, expected):
    assert should_refuse(decision, 0.9) is expected


def test_confident_gate_refuses_without_waiting_for_the_llm():
    release = threading.Event()
    result, refused = run_gated(
        blocked_until(release, "llm"), lambda _: REFUSE, "q", 0.9
    )
    assert result is None and refused == REFUSE
    release.set()


def test_in_scope_waits_for_the_llm():
    done = threading.Event()

    def gate(_):
        done.set()
        return GateDecision("numeric", 0.01, "other")

    assert run_gated(blocked_until(done, "llm"), gate, "q", 0.9) == ("llm", None)


def test_a_failing_gate_falls_back_to_the_llm():
    failed = threading.Event()

    def gate(_):
        failed.set()
        raise httpx.ConnectError("down")

    assert run_gated(blocked_until(failed, "llm"), gate, "q", 0.9) == ("llm", None)


def test_a_slow_gate_does_not_delay_the_llm():
    release = threading.Event()
    assert run_gated(lambda: "llm", blocked_until(release, REFUSE), "q", 0.9) == (
        "llm",
        None,
    )
    release.set()


def test_node_writes_a_refusal_from_the_gate():
    release = threading.Event()

    class SlowLLM:
        parse = staticmethod(blocked_until(release, None))

    out = classify_node(SlowLLM(), gate=lambda _: REFUSE)({"question": "cotação?"})
    release.set()
    assert out == {
        "intent": "out_of_scope",
        "refusal_reason": "quote",
        "company_texts": [],
        "fiscal_years": [],
    }


def test_gate_and_llm_receive_the_follow_up_context():
    state = {"question": "e em 2024?", "last_entities": [{"name": "Vale"}]}
    llm = FakeLLM([{"intent": "numeric"}])
    classify_node(llm)(state)
    assert llm.prompts == [user_text(state)] and "Vale" in llm.prompts[0]


def test_gate_metrics():
    pairs = [("numeric", "out_of_scope"), ("out_of_scope", "out_of_scope"), ("out_of_scope", "textual")]  # fmt: skip
    assert false_refusals(pairs) == 1 and refusal_recall(pairs) == 0.5
    assert brier([(1.0, True), (0.5, False)]) == 0.125
    assert percentile([4, 1, 3, 2], 0.5) == 2 and percentile([1, 2], 0.95) == 2


def test_hard_set_file_matches_its_builder():
    lines = Path("golden/e10_hard_dev.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(x) for x in lines] == build()
