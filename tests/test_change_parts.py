"""Where a change happened (graph/change_parts.py): code writes it, from verified parts."""

from decimal import Decimal

import pytest
from test_change import BEFORE, GROWTH, NOW, WHY, keys, outcome
from test_metrics import NON_FIN, acc, add_doc, conn  # noqa: F401  (fixture reused)
from test_numeric_branch import item

from dupla_entrada.graph.answer import (
    build_user_prompt,
    sources_of,
    synthesize_node,
    verify_node,
)
from dupla_entrada.graph.change_parts import (
    add_parts,
    part_sentences,
    parts_shown,
)
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.numeric import get_metric_node, validate_plan
from dupla_entrada.metrics.definitions import DEFINITIONS
from dupla_entrada.metrics.model import AccountNotFound
from dupla_entrada.rag.generate import Answer
from dupla_entrada.tools.core import get_metric
from dupla_entrada.tools.schemas import MetricName

PROFIT = (
    "operating_result",
    "financial_result",
    "income_tax",
    "discontinued_operations",
)
BANK = ("intermediation_result", "other_operating_result", *PROFIT[2:])


def statement(year, operating, financial, tax, discontinued=0, **fields):
    values = zip(PROFIT, (operating, financial, tax, discontinued), strict=True)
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
    added = add_parts([item(year=2025)], WHY)
    assert keys(added) == [(p, y) for y in (2025, 2024) for p in (*PROFIT, *BANK[:2])]
    assert all(i["auto"] for i in added)
    both = [item(year=2024), item(year=2025)]
    assert keys(add_parts(both, WHY)) == keys(added)
    growth = item(metric="yoy_growth", year=2025, base_metric="net_income")
    assert keys(add_parts([growth], WHY)) == keys(added)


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
    assert add_parts(items, question) == []


def test_a_bank_gets_its_own_parts():
    added = add_parts([item(year=2025)], WHY)
    valid, _ = validate_plan(added, {1}, {1: "bank"}, 2026)
    assert {i["metric"] for i in valid} == set(BANK)
    company, _ = validate_plan(added, {1}, {1: "non_financial"}, 2026)
    assert {i["metric"] for i in company} == set(PROFIT)


def test_the_line_that_moved_most_in_the_direction_of_the_profit_is_named():
    text = part_sentences(SUZANO, WHY)
    assert "contribuiu para essa variação foi o resultado financeiro" in text
    assert "de -R$ 28,80 bilhões (2024) para R$ 9,80 bilhões (2025)" in text
    assert "direção contrária" not in text  # the tax took back less than half
    assert text.endswith("não o motivo.")


def test_a_line_that_took_back_half_of_it_is_named_too():
    """Localiza: the operating result rose 2 billion and the profit 60 million."""
    text = part_sentences(
        year_of(2024, 5_800, -3_500, -500) + year_of(2025, 7_800, -5_000, -900), WHY
    )
    assert "foi o resultado operacional" in text
    assert "contrária, pesou o resultado financeiro, de -R$ 3,50 bilhões" in text


def test_a_fall_names_the_line_that_fell():
    text = part_sentences(
        year_of(2024, 900, -100, -200) + year_of(2025, 880, -600, -100), WHY
    )
    assert "foi o resultado financeiro, de -R$ 100,00 milhões" in text


def test_nothing_is_said_when_the_parts_cannot_be_trusted():
    broken = [*SUZANO[:-1], outcome("1", 2025, "discontinued_operations", auto=True)]
    other_scope = year_of(2024, 15_000, -28_800, 6_800, scope="individual") + SUZANO[5:]
    same = year_of(2024, 10, -2, -1) + year_of(2025, 10, -1, -2)
    for outcomes in (SUZANO[:-1], SUZANO[5:], broken, other_scope, same, []):
        assert part_sentences(outcomes, WHY) == ""
        assert parts_shown(outcomes, WHY) == []


def test_two_values_for_one_line_are_refused():
    twice = [*SUZANO, outcome("1", 2025, "financial_result", scope="individual")]
    assert part_sentences(twice, WHY) == ""


@pytest.mark.parametrize("field", ["doc_id", "fiscal_year_end", "scope"])
def test_a_total_and_parts_from_different_filings_are_not_mixed(field):
    """A restated total must not be split with the parts of the first filing, even if they add up."""
    first, *rest = SUZANO
    restated = first | {"result": first["result"] | {field: "other"}}
    assert part_sentences([restated, *rest], WHY) == ""


def test_a_part_the_user_asked_for_is_not_planned_twice():
    asked = [item(year=2025), item(metric="financial_result", year=2025)]
    added = keys(add_parts(asked, WHY))
    assert ("financial_result", 2025) not in added and len(added) == 11


@pytest.mark.parametrize(("tax", "named"), [(-50, True), (-49, False)])
def test_the_line_against_is_named_from_exactly_half(tax, named):
    text = part_sentences(year_of(2024, 100, 0, 0) + year_of(2025, 200, 0, tax), WHY)
    assert ("Na direção contrária" in text) is named


def test_two_companies_are_named():
    def other(o):
        request = o["request"] | {"cvm_code": 2}
        return o | {"request": request, "result": o["result"] | {"company_name": "VALE", "cvm_code": 2}}  # fmt: skip

    text = part_sentences([*SUZANO, *map(other, SUZANO)], WHY)
    assert "resultados da SUZANO," in text and "resultados da VALE," in text


def test_leaving_the_sentence_out_is_logged_but_not_for_a_bank(caplog):
    part_sentences(SUZANO[:-1], WHY)
    assert "change parts left out" in caplog.text
    caplog.clear()
    part_sentences([NOW, BEFORE], WHY)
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
    insurer = [acc("3.07", "Resultado Antes do Resultado Financeiro e dos Tributos"),
               acc("3.08", "Resultado Financeiro"), acc("3.08.01", "Resultado Financeiro"),
               acc("3.10", "Imposto de Renda e Contribuição Social sobre o Lucro"),
               acc("3.12", "Resultado Líquido de Operações Descontinuadas")]  # fmt: skip
    codes = [DEFINITIONS[p, "non_financial"].selector(insurer)[0].account_code for p in PROFIT]  # fmt: skip
    assert codes == ["3.07", "3.08", "3.10", "3.12"]
    with pytest.raises(AccountNotFound):
        DEFINITIONS["financial_result", "non_financial"].selector(insurer[:1])


def two_years(total, before, after):
    """`before` and `after`: (total, {part: value}), in millions."""
    out = []
    for year, (whole, parts) in ((2024, before), (2025, after)):
        out.append(outcome(str(whole * 10**6), year, total, auto=year == 2024))
        out += [outcome(str(v * 10**6), year, p, auto=True) for p, v in parts.items()]
    return out


def bank(*values):
    return sum(values), dict(zip(BANK, values, strict=True))


def test_a_bank_names_its_own_lines():
    """Banco do Brasil: the other operating result fell and the tax softened it."""
    before, after = bank(104_000, -76_800, 1_500, 0), bank(101_000, -95_400, 11_200, 0)
    text = part_sentences(two_years("net_income", before, after), WHY)
    assert "foi a linha de outras receitas e despesas operacionais" in text
    assert "contrária, pesou a linha de imposto de renda" in text


DEBT_WHY = "Por que a dívida bruta da Energisa mudou em 2025?"


def debt(local, foreign, debentures, leases, loans, current, non_current):
    """Every part a company files, whatever split adds up."""
    parts = {"debt_local_currency": local, "debt_foreign_currency": foreign, "debt_debentures": debentures,
             "debt_leases": leases, "debt_loans": loans, "debt_current": current, "debt_non_current": non_current}  # fmt: skip
    return current + non_current, parts


@pytest.mark.parametrize(
    ("before", "after", "named"),
    [
        # by currency and type, when that adds up
        (debt(8_800, 7_500, 18_800, 0, 16_300, 5_100, 30_000),
         debt(10_200, 5_800, 28_500, 0, 16_000, 6_500, 38_000), "o saldo de debêntures, de R$ 18,80"),
        # no currency: by type
        (debt(0, 0, 4_000, 15_000, 60_000, 9_000, 70_000),
         debt(0, 0, 3_000, 15_000, 90_000, 9_000, 99_000), "o saldo de empréstimos e financiamentos, de"),
        # only the two totals
        (debt(0, 0, 0, 0, 0, 1_400, 3_200), debt(0, 0, 0, 0, 0, 1_000, 3_900), "a parcela de longo prazo"),
        # one line is the whole debt: naming it says nothing, so the next split is used
        (debt(500, 0, 0, 0, 500, 100, 400), debt(900, 0, 0, 0, 900, 100, 800), "a parcela de longo prazo"),
    ],
)  # fmt: skip
def test_debt_uses_the_first_split_that_adds_up(before, after, named):
    text = part_sentences(two_years("gross_debt", before, after), DEBT_WHY)
    assert text.startswith(f"No balanço, o que mais contribuiu para essa variação foi {named}")  # fmt: skip
    assert text.endswith("Isso mostra onde a dívida mudou, não o motivo.")


def test_the_year_before_the_first_filing_is_read_from_its_previous_column(conn):  # noqa: F811
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN, previous_factor=Decimal(2))
    conn.execute("UPDATE dfp_account SET fiscal_year_end = '2024-12-31' WHERE period_order = 'previous'")  # fmt: skip
    asked = get_metric(conn, 1, MetricName.NET_INCOME, 2024)
    assert asked["type"] == "PeriodNotFound"  # a year the user asks about: as before
    now = get_metric(conn, 1, MetricName.NET_INCOME, 2025)["results"][0]
    found = get_metric(conn, 1, MetricName.NET_INCOME, 2024, previous_column=True)
    before = found["results"][0]
    assert Decimal(before["value"]) == 2 * Decimal(now["value"])
    assert before["fiscal_year_end"] == "2024-12-31"


def test_only_the_items_added_by_code_read_the_previous_column():
    seen = []

    def run_tool(*args, **kwargs):
        seen.append(kwargs)
        return {"results": []}

    node = get_metric_node(run_tool)
    node({"request": item(year=2024)})
    node({"request": item(year=2023, auto=True)})
    assert seen == [{}, {"previous_column": True}]
