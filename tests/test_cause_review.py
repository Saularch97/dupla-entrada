"""The human review of the causes (scripts/cause_review.py): what goes in and how it is counted."""

import runpy

import pytest

review = runpy.run_path("scripts/cause_review.py")


@pytest.mark.parametrize(
    ("answer", "states"),
    [
        ("O lucro subiu por maior receita [1].\n\nNa demonstração de resultados, ...", True),
        ("O lucro subiu. Os documentos não explicam a mudança [1].", False),
        ("O lucro subiu. Não há explicação nos documentos [1].", False),
        ("O lucro subiu. A evidência não esclarece o motivo [1].", False),
        ("", False),
        ("Não consegui verificar os números desta resposta.", False),
    ],
)  # fmt: skip
def test_only_answers_that_state_a_cause_are_reviewed(answer, states):
    assert bool(review["cause_of"](answer)) is states


@pytest.mark.parametrize("separator", [",", ";"])
def test_the_score_shows_the_rate_over_the_decided_and_over_all(
    tmp_path, capsys, separator
):
    path = tmp_path / "labels.csv"
    path.write_text(
        "\ufeffbuild,id,question,verdict,problem,note\r\n"
        "x,c01,A?,right,,\r\nx,c02,B?,wrong,a quarter,nota\r\nx,c03,C?,unsure,,\r\nx,c04,D?,,,\r\n".replace(
            ",", separator
        ),
        "utf-8",
    )
    review["score"](path)
    out = capsys.readouterr().out
    assert (
        "right: 1/2 decided, 1/4 of all" in out
        and "- c02 B? [wrong, a quarter] nota" in out
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("id,question\nc01,A?\n", "columns missing"),
        ("build,id,question,verdict,problem,note\nx,c01,A?,certo,,\n", "unknown verdicts"),
    ],
)  # fmt: skip
def test_a_file_that_is_not_a_label_file_is_refused(tmp_path, text, error):
    path = tmp_path / "labels.csv"
    path.write_text(text, "utf-8")
    with pytest.raises(SystemExit, match=error):
        review["score"](path)
