"""Where the net income changed (graph/profit_parts.py): code writes it, from verified parts."""

import pytest
from test_change import BEFORE, GROWTH, NOW, WHY, keys, outcome
from test_numeric_branch import item

from dupla_entrada.graph.answer import (
    build_user_prompt,
    sources_of,
    synthesize_node,
    verify_node,
)
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.numeric import validate_plan
from dupla_entrada.graph.profit_parts import (
    PARTS,
    add_profit_parts,
    parts_shown,
    profit_sentences,
)
from dupla_entrada.metrics.definitions import DEFINITIONS
from dupla_entrada.metrics.model import AccountNotFound
from dupla_entrada.rag.generate import Answer


def statement(year, operating, financial, tax, discontinued=0, **fields):
    values = zip(PARTS, (operating, financial, tax, discontinued), strict=True)
    return [
        outcome(str(value * 10**6), year, part, auto=True, **fields)
        for part, value in values
    ]


def year_of(year, operating, financial, tax, discontinued=0, **fields):
    total = operating + financial + tax + discontinued
    net = outcome(str(total * 10**6), year, auto=year == 2024, **fields)
    return [net, *statement(year, operating, financial, tax, discontinued, **fields)]


SUZANO = year_of(2024, 15_000, -28_800, 6_800) + year_of(2025, 10_600, 9_800, -7_000)
for o in SUZANO:  # what `NumericResult` requires
    o["result"] |= {"plan_type": "non_financial", "rule_version": 1}


def test_the_parts_of_both_years_are_added_only_for_a_change_of_the_year():
    added = add_profit_parts([item(year=2025)], WHY)
    assert keys(added) == [(p, y) for y in (2025, 2024) for p in PARTS]
    assert all(i["auto"] for i in added)
    both = [item(year=2024), item(year=2025)]
    assert keys(add_profit_parts(both, WHY)) == keys(added)
    growth = item(metric="yoy_growth", year=2025, base_metric="net_income")
    assert keys(add_profit_parts([growth], WHY)) == keys(added)


@pytest.mark.parametrize(
    ("items", "question"),
    [
        ([item(year=2025)], "Qual o lucro em 2025?"),
        ([item(year=2025)], "Por que o lucro caiu no 1T25?"),
        ([item(metric="revenue", year=2025)], "Por que a receita caiu em 2025?"),
        ([item(year=2020), item(year=2025)], WHY),
    ],
)
def test_other_questions_add_no_parts(items, question):
    assert add_profit_parts(items, question) == []


def test_a_bank_has_no_parts():
    added = add_profit_parts([item(year=2025)], WHY)
    valid, _ = validate_plan(added, {1}, {1: "bank"}, 2026)
    assert valid == []


def test_the_line_that_moved_most_in_the_direction_of_the_profit_is_named():
    text = profit_sentences(SUZANO, WHY)
    assert "contribuiu para essa variação foi o resultado financeiro" in text
    assert "de -R$ 28,80 bilhões (2024) para R$ 9,80 bilhões (2025)" in text
    assert "direção contrária" not in text  # the tax took back less than half
    assert text.endswith("não o motivo.")


def test_a_line_that_took_back_half_of_it_is_named_too():
    """Localiza: the operating result rose 2 billion and the profit 60 million."""
    text = profit_sentences(
        year_of(2024, 5_800, -3_500, -500) + year_of(2025, 7_800, -5_000, -900), WHY
    )
    assert "foi o resultado operacional" in text
    assert "contrária, pesou o resultado financeiro, de -R$ 3,50 bilhões" in text


def test_a_fall_names_the_line_that_fell():
    text = profit_sentences(
        year_of(2024, 900, -100, -200) + year_of(2025, 880, -600, -100), WHY
    )
    assert "foi o resultado financeiro, de -R$ 100,00 milhões" in text


def test_nothing_is_said_when_the_parts_cannot_be_trusted():
    broken = [*SUZANO[:-1], outcome("1", 2025, "discontinued_operations", auto=True)]
    other_scope = year_of(2024, 15_000, -28_800, 6_800, scope="individual") + SUZANO[5:]
    same = year_of(2024, 10, -2, -1) + year_of(2025, 10, -1, -2)
    for outcomes in (SUZANO[:-1], SUZANO[5:], broken, other_scope, same, []):
        assert profit_sentences(outcomes, WHY) == ""
        assert parts_shown(outcomes, WHY) == []


def test_two_values_for_one_line_are_refused():
    twice = [*SUZANO, outcome("1", 2025, "financial_result", scope="individual")]
    assert profit_sentences(twice, WHY) == ""


def test_a_part_the_user_asked_for_is_not_planned_twice():
    asked = [item(year=2025), item(metric="financial_result", year=2025)]
    added = keys(add_profit_parts(asked, WHY))
    assert ("financial_result", 2025) not in added and len(added) == 7


@pytest.mark.parametrize(("tax", "named"), [(-50, True), (-49, False)])
def test_the_line_against_is_named_from_exactly_half(tax, named):
    text = profit_sentences(year_of(2024, 100, 0, 0) + year_of(2025, 200, 0, tax), WHY)
    assert ("Na direção contrária" in text) is named


def test_two_companies_are_named():
    def other(o):
        request = o["request"] | {"cvm_code": 2}
        return o | {"request": request, "result": o["result"] | {"company_name": "VALE"}}  # fmt: skip

    text = profit_sentences([*SUZANO, *map(other, SUZANO)], WHY)
    assert "resultados da SUZANO," in text and "resultados da VALE," in text


def test_leaving_the_sentence_out_is_logged_but_not_for_a_bank(caplog):
    profit_sentences(SUZANO[:-1], WHY)
    assert "profit parts left out" in caplog.text
    caplog.clear()
    profit_sentences([NOW, BEFORE], WHY)
    assert caplog.text == ""


def test_code_adds_the_sentence_after_the_answer_and_the_verifier_checks_it():
    state = {"question": WHY, "intent": "numeric", "numeric_results": SUZANO}
    answer = Answer(answer="Os documentos não explicam.", citations=[], conclusive=True)
    out = synthesize_node(FakeLLM([answer]))(state)
    assert out["draft"].startswith("Os documentos não explicam.\n\nNa demonstração")
    assert verify_node({**state, **out})["verdict"]["ok"]
    wrong = out["draft"].replace("9,80", "9,90")
    assert not verify_node({**state, **out, "draft": wrong})["verdict"]["ok"]


def test_the_model_does_not_see_the_parts_and_the_sources_list_the_ones_shown():
    state = {"question": WHY, "numeric_results": SUZANO}
    assert "resultado financeiro" not in build_user_prompt(state)
    shown = [s["metric"] for s in sources_of(state)]
    assert shown == ["net_income", "net_income", "financial_result", "financial_result"]
    plain = {"question": WHY, "numeric_results": [NOW, BEFORE, GROWTH]}
    assert [s["metric"] for s in sources_of(plain)] == ["net_income", "net_income"]


def test_the_parts_are_found_by_name_whatever_the_code():
    from test_metrics import acc

    insurer = [acc("3.07", "Resultado Antes do Resultado Financeiro e dos Tributos"),
               acc("3.08", "Resultado Financeiro"), acc("3.08.01", "Resultado Financeiro"),
               acc("3.10", "Imposto de Renda e Contribuição Social sobre o Lucro"),
               acc("3.12", "Resultado Líquido de Operações Descontinuadas")]  # fmt: skip
    codes = [DEFINITIONS[p, "non_financial"].selector(insurer)[0].account_code for p in PARTS]  # fmt: skip
    assert codes == ["3.07", "3.08", "3.10", "3.12"]
    with pytest.raises(AccountNotFound):
        DEFINITIONS["financial_result", "non_financial"].selector(insurer[:1])
