"""The human review of the causes (scripts/cause_review.py): what goes in and how it is counted."""

import runpy

import pytest

review = runpy.run_path("scripts/cause_review.py")


@pytest.mark.parametrize(
    ("answer", "states"),
    [
        ("O lucro subiu por maior receita [1].\n\nNa demonstração de resultados, ...", True),
        ("O lucro subiu. Os documentos não explicam a mudança [1].", False),
        ("Não consegui verificar os números desta resposta.", False),
    ],
)  # fmt: skip
def test_only_answers_that_state_a_cause_are_reviewed(answer, states):
    assert bool(review["cause_of"](answer)) is states


def test_the_score_counts_only_the_decided_ones(tmp_path, capsys):
    path = tmp_path / "labels.csv"
    path.write_text(
        "\ufeffid,question,verdict,problem,note\r\n"
        "c01,A?,right,,\r\nc02,B?,wrong,a quarter,nota\r\nc03,C?,unsure,,\r\nc04,D?,,,\r\n",
        "utf-8",
    )
    review["score"](path)
    out = capsys.readouterr().out
    assert "right: 1/2" in out and "- c02 B? [wrong, a quarter] nota" in out
