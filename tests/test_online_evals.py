"""Online evals: which scores a finished run gets, and how they are sent. No network."""

import httpx
import langfuse
from langchain_core.callbacks import BaseCallbackHandler

from dupla_entrada.api.main import create_app
from dupla_entrada.observability import record_scores
from dupla_entrada.verify.online import Score, judge_input_of, scores_of

OK = {"ok": True, "reason": ""}
BAD = {"ok": False, "reason": "12"}


def checked(**extra):
    return {
        "status": "answered",
        "synth_attempts": 1,
        "final": False,
        "verdict": OK,
        "intent": "numeric",
    } | extra


class Handler:
    last_trace_id = "abc"


class FakeClient:
    def __init__(self):
        self.sent = []
        self.observations = []

    def create_score(self, **score):
        self.sent.append(score)

    def start_observation(self, **observation):
        self.observations.append(observation)
        return self

    def end(self):
        pass


def by_name(state):
    return {s.name: s.value for s in scores_of(state)}


def test_a_checked_answer_reports_status_verifier_and_retries():
    assert scores_of(checked()) == [
        Score("status", "answered", "CATEGORICAL"),
        Score("intent", "numeric", "CATEGORICAL"),
        Score("verifier_passed", 1.0, "BOOLEAN"),
        Score("synth_retries", 0.0, "NUMERIC"),
    ]


def test_a_blocked_answer_after_a_retry():
    scores = by_name(checked(status="unverified", verdict=BAD, synth_attempts=2))
    assert scores["verifier_passed"] == 0.0 and scores["synth_retries"] == 1.0


def test_a_refusal_ignores_the_verdict_left_by_the_previous_turn():
    state = {
        "status": "refused",
        "refusal_reason": "quote",
        "intent": "out_of_scope",
        "synth_attempts": 0,
        "verdict": OK,
    }
    assert by_name(state) == {
        "status": "refused",
        "intent": "out_of_scope",
        "refusal_reason": "quote",
    }


def test_a_deterministic_message_is_not_counted_as_verified():
    state = checked(status="inconclusive", final=True)
    assert by_name(state) == {"status": "inconclusive", "intent": "numeric"}


def test_scores_go_to_the_trace_with_a_stable_id(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(langfuse, "get_client", lambda: client)
    record_scores([Handler()], checked())
    assert [s["trace_id"] for s in client.sent] == ["abc"] * 4
    assert client.sent[0]["score_id"] == "abc-status"


def test_without_a_trace_nothing_is_sent(monkeypatch):
    monkeypatch.setattr(langfuse, "get_client", lambda: 1 / 0)
    record_scores([], checked())
    record_scores([object()], checked())


def test_a_langfuse_failure_does_not_raise(monkeypatch):
    monkeypatch.setattr(langfuse, "get_client", lambda: 1 / 0)
    record_scores([Handler()], checked())


async def test_the_api_scores_the_run_it_just_answered(monkeypatch):
    from test_api import make_backend

    class Traced(BaseCallbackHandler):
        last_trace_id = "abc"

    client = FakeClient()
    monkeypatch.setattr(langfuse, "get_client", lambda: client)
    backend = make_backend()
    backend.callbacks = lambda: [Traced()]
    app = create_app(lambda: backend)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as http,
    ):
        await http.post("/ask", json={"question": "o que anunciou?"})
    assert "status" in [s["name"] for s in client.sent]


def textual(**extra):
    return (
        checked(
            intent="textual",
            question="O que anunciou?",
            evidence=[{"n": 1, "text": "trecho"}],
            numeric_results=[],
            draft="Anunciou X [1].",
        )
        | extra
    )


def test_the_judge_reads_the_question_the_passages_and_the_draft():
    judged = judge_input_of(textual())
    assert judged.input == {
        "question": "O que anunciou?",
        "facts": [],
        "evidence": ["trecho"],
    }
    assert judged.output == {"answer": "Anunciou X [1]."}


def test_a_mixed_answer_gives_the_judge_the_formatted_facts():
    result = {
        "company_name": "VALE",
        "metric": "net_income",
        "value": "11810000000",
        "unit": "BRL",
        "fiscal_year_end": "2025-12-31",
        "scope": "consolidated",
        "version": 1,
    }
    state = textual(intent="mixed", numeric_results=[{"result": result}])
    facts = judge_input_of(state).input["facts"]
    assert len(facts) == 1 and "R$ 11,81 bilhões" in facts[0]


def test_what_is_not_judged():
    assert judge_input_of(textual(intent="numeric")) is None
    assert judge_input_of(textual(status="unverified")) is None
    assert judge_input_of(textual(status="inconclusive", final=True)) is None
    assert judge_input_of(textual(synth_attempts=0)) is None


def test_the_judge_input_is_recorded_on_the_same_trace(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(langfuse, "get_client", lambda: client)
    record_scores([Handler()], textual())
    [observation] = client.observations
    assert observation["name"] == "judge_input"
    assert observation["trace_context"] == {"trace_id": "abc"}


def test_a_numeric_answer_records_no_judge_input(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(langfuse, "get_client", lambda: client)
    record_scores([Handler()], textual(intent="numeric"))
    assert client.observations == []


def test_the_topic_of_the_question_is_a_score():
    state = {"status": "refused", "intent": "out_of_scope"}
    assert ("intent", "out_of_scope", "CATEGORICAL") in [
        tuple(s) for s in scores_of(state)
    ]
    for state in ({"status": "answered"}, {"status": "answered", "intent": ""}):
        assert ("intent", "unknown", "CATEGORICAL") in [
            tuple(s) for s in scores_of(state)
        ]
