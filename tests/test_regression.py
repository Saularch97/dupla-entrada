import json
import random
from types import SimpleNamespace

import pytest

from dupla_entrada.evals.regression import (
    Case,
    ScoreRow,
    SynthesisCall,
    build_case,
    merge_cases,
    pick_traces,
    recurred,
    redact,
    synthesis_call,
)

CALL = SynthesisCall(
    "system", "Pergunta: lucro da WEG?\n\nFATOS:\n(nenhum)", "resposta"
)


def case(**changes) -> Case:
    base = build_case("t1", "wrong", "data errada", CALL, "2026-12-27")
    return base.model_copy(update=changes)


def test_every_flagged_trace_is_picked_and_the_sample_only_takes_unflagged_ones():
    scores = [
        ScoreRow("bad_status", "status", "inconclusive"),
        ScoreRow("bad_judge", "status", "answered"),
        ScoreRow("bad_judge", "faithful", 0),
        ScoreRow("bad_verifier", "verifier_passed", False),
        ScoreRow("ok1", "status", "answered"),
        ScoreRow("ok2", "status", "answered"),
        ScoreRow("ok2", "faithful", 1),
        ScoreRow("refused", "status", "refused"),
    ]
    picked = dict(pick_traces(scores, 10, random.Random(0)))
    assert picked == {
        "bad_status": "status=inconclusive",
        "bad_judge": "faithful failed",
        "bad_verifier": "verifier_passed failed",
        "ok1": "random sample",
        "ok2": "random sample",
    }
    assert len(pick_traces(scores, 1, random.Random(0))) == 4


def test_redact_removes_contacts_and_keeps_financial_numbers():
    text = "ri@empresa.com.br, CPF 123.456.789-09, (11) 91234-5678"
    assert redact(text) == "[email], CPF [cpf], [telefone]"
    money = "R$ 2,141847479 por ação em 07/03/2025, PL 1.087/25, 2024-2025"
    assert redact(money) == money


def observation(id, name, type="SPAN", parent=None, start=0, input=None, output=None):
    return SimpleNamespace(
        id=id,
        name=name,
        type=type,
        parent_observation_id=parent,
        start_time=start,
        input=input,
        output=output,
    )


def generation(id, parent, start, user, answer):
    return observation(
        id,
        "OpenAI-generation",
        "GENERATION",
        parent,
        start,
        json.dumps(
            [{"role": "system", "content": "s"}, {"role": "user", "content": user}]
        ),
        json.dumps({"content": json.dumps({"answer": answer})}),
    )


def test_synthesis_call_takes_the_last_call_of_synthesize_only():
    observations = [
        observation("plan", "plan_metrics"),
        observation("syn", "synthesize"),
        generation("g0", "plan", 9, "planner", "no"),
        generation("g2", "syn", 2, "retry", "second"),
        generation("g1", "syn", 1, "first try", "first"),
    ]
    assert synthesis_call(observations) == SynthesisCall("s", "retry", "second")


def test_synthesis_call_is_none_without_a_model_answer_or_with_another_shape():
    assert synthesis_call([observation("syn", "synthesize")]) is None
    broken = observation("g", "x", "GENERATION", "syn", 0, "text", None)
    assert synthesis_call([observation("syn", "synthesize"), broken]) is None


def test_only_wrong_reviews_with_a_model_call_become_cases():
    assert build_case("t", "correct", None, CALL, "d") is None
    assert build_case("t", "wrong", None, None, "d") is None
    built = build_case("t", "wrong", "avise ana@x.com", CALL, "2026-12-27")
    assert built.question == "lucro da WEG?"
    assert built.user_prompt == CALL.user and built.reason == "avise [email]"
    assert built.forbidden is None and len(built.system_sha) == 12


def test_exporting_again_keeps_hand_edits_and_does_not_duplicate():
    edited = case(forbidden="pagamento em março")
    other = case(id="t2")
    merged = merge_cases([edited], [case(), other, other])
    assert [c.id for c in merged] == ["t1", "t2"]
    assert merged[0].forbidden == "pagamento em março"


def test_the_hand_written_pattern_wins_over_the_judge():
    with_pattern = case(forbidden=r"pagamento.{0,20}março")
    assert recurred(with_pattern, "Pagamento previsto para MARÇO", True)
    assert not recurred(with_pattern, "data de corte em março", False)
    assert recurred(case(), "x", False) and not recurred(case(), "x", True)
    with pytest.raises(ValueError):
        recurred(case(), "x", None)
