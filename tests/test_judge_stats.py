"""Agreement statistics for the judge calibration (card F3-13)."""

import json
from pathlib import Path

import pytest

from dupla_entrada.evals.judge import accuracy, cohen_kappa, user_prompt


def test_perfect_agreement_is_kappa_one():
    x = [True, False, True, False]
    assert cohen_kappa(x, x) == 1.0 and accuracy(x, x) == 1.0


def test_complete_disagreement_is_kappa_minus_one():
    assert cohen_kappa([True, False, True, False], [False, True, False, True]) == -1.0


def test_agreement_at_chance_level_is_kappa_zero():
    # rater B says True for every item: 50% accuracy on a balanced set, kappa 0
    assert cohen_kappa([True, False, True, False], [True, True, True, True]) == 0.0


def test_known_textbook_value():
    # 20 agree on yes, 5 a-yes b-no, 10 a-no b-yes, 15 agree on no: kappa = 0.4
    a = [True] * 25 + [False] * 25
    b = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    assert cohen_kappa(a, b) == pytest.approx(0.4)


def test_accuracy_alone_hides_a_lazy_judge():
    labels = [True] * 9 + [False]
    lazy = [True] * 10
    assert accuracy(labels, lazy) == 0.9 and cohen_kappa(labels, lazy) == 0.0


def test_inputs_must_match():
    with pytest.raises(ValueError):
        accuracy([True], [True, False])


def test_the_labelled_set_is_well_formed():
    cases = [
        json.loads(line)
        for line in Path("golden/judge_cases.jsonl").read_text("utf-8").splitlines()
    ]
    # 15 + 15 built by construction, plus j31: a real answer the judge wrongly approved
    assert len(cases) == 31 and sum(c["faithful"] for c in cases) == 15
    assert len({c["id"] for c in cases}) == 31 and all(
        c["contexts"] and c["answer"] for c in cases
    )


def test_user_prompt_lists_every_context():
    text = user_prompt("p?", ["a", "b"], "r")
    assert "- a\n- b" in text and text.endswith("r")
