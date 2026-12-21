"""Tests for the numeric verifier and the E8 mutation test (card F1-12, RN-12). Pure: no database."""

from datetime import date
from decimal import Decimal

import pytest

from dupla_entrada.evals.mutants import mutate
from dupla_entrada.formatting import format_value
from dupla_entrada.tools.schemas import MetricName, NumericResult, Provenance, Scope
from dupla_entrada.verify.numbers import extract_numbers, verify

# --- fixture results (as if returned by get_metric) ---------------------------------------------


def make(
    metric: MetricName,
    value: str,
    unit: str,
    *,
    code="3.11",
    label="",
    end=date(2025, 12, 31),
) -> NumericResult:
    source = Provenance(
        doc_id=1, version=2, ref_date=end, fiscal_year_end=end, scope=Scope.CONSOLIDATED,
        statement="DRE", account_code=code, account_name="conta", source_file="dfp_cia_aberta_DRE_con_2025.csv",
    )  # fmt: skip
    return NumericResult(
        metric=metric, value=Decimal(value), unit=unit, label=label, cvm_code=1, company_name="ITAÚ", plan_type="bank",
        rule_version=1, scope=Scope.CONSOLIDATED, fiscal_year_end=end, doc_id=1, version=2, provenance=[source],
    )  # fmt: skip


RESULTS = {
    "net_income": make(MetricName.NET_INCOME, "45849000000", "BRL"),
    "equity": make(MetricName.EQUITY, "215076000000", "BRL"),
    "cash": make(MetricName.CASH, "850300000", "BRL"),  # in millions
    "loss": make(MetricName.NET_INCOME, "-2500000000", "BRL"),
    "roe": make(MetricName.ROE, "0.2132", "ratio"),
    "eps": make(MetricName.EPS, "4.05", "BRL_per_share", label="ON"),
    "small": make(MetricName.CASH, "1234567.89", "BRL"),
}

# --- extract_numbers: a table of strings -> expected values ----------------------------------------

CASES = [
    ("R$ 45,85 bilhões", "45850000000", "brl"),
    ("R$ 1,2 bi", "1200000000", "brl"),
    ("R$ 1,2 bilhão", "1200000000", "brl"),
    ("R$ 3 mi", "3000000", "brl"),
    ("R$ 850,3 milhões", "850300000", "brl"),
    ("387.118 milhões", "387118000000", "brl"),
    ("R$ 497.549.000.000", "497549000000", "brl"),
    ("R$ 5 mil", "5000", "brl"),
    ("R$ 1,5 trilhão", "1500000000000", "brl"),
    ("R$ 1.234,56", "1234.56", "brl"),
    ("R$ 0,50", "0.50", "brl"),
    ("12,5%", "12.5", "percent"),
    ("12,5 %", "12.5", "percent"),
    ("100%", "100", "percent"),
    ("0,8%", "0.8", "percent"),
    ("4,05", "4.05", "number"),
    ("1.234,56", "1234.56", "number"),
    ("R$ 2.025,00", "2025.00", "brl"),  # looks like a year but has R$ and decimals
    ("R$ 2025 mil", "2025000", "brl"),
    ("-R$ 2,5 bi", "2500000000", "brl"),
    ("R$ -2,5 bi", "2500000000", "brl"),
    ("o lucro foi de R$ 45,85 bilhões em 2025", "45850000000", "brl"),
    ("margem de 22,2% no ano", "22.2", "percent"),
    ("crescimento de 7,69%.", "7.69", "percent"),
    ("(R$ 10 milhões)", "10000000", "brl"),
]


@pytest.mark.parametrize(("text", "value", "kind"), CASES)
def test_extract_numbers_table(text, value, kind):
    found = extract_numbers(text).numbers

    assert len(found) == 1
    assert (found[0].value, found[0].kind) == (Decimal(value), kind)


@pytest.mark.parametrize(
    "text",
    [
        "em 2025",  # a year
        "exercício de 2024 e 2025",
        "em 31/12/2025",  # dates
        "em 2025-12-31",
        "em 31 de dezembro de 2025",
        "conta 3.11",  # account codes
        "contas 2.01.04 e 2.02.01",
        "3.99.01.01",
        "1. Lucro\n2) Receita",  # list numbering
        "versão 2 do documento",
        "ID_DOC 154741",
        "CD_CVM 9512",
        "regra v1",
        "a B3 divulgou",  # letters + digits
        "Fonte: CVM",
    ],
)
def test_things_that_are_not_values_are_ignored(text):
    assert extract_numbers(text).numbers == ()


def test_years_and_dates_are_collected_separately():
    assert set(extract_numbers("de 2024 até 31/12/2025 e 2023-01-01").years) == {
        2023,
        2024,
        2025,
    }


def test_tolerance_is_half_a_unit_of_the_last_digit_shown():
    assert extract_numbers("R$ 45,85 bilhões").numbers[0].tolerance == Decimal(
        "5000000.000"
    )
    assert extract_numbers("R$ 45 bilhões").numbers[0].tolerance == Decimal(
        "500000000.0"
    )
    assert extract_numbers("12,5%").numbers[0].tolerance == Decimal("0.05")


# --- verify -------------------------------------------------------------------------------------------


def test_correct_answer_passes_with_the_formatter_output():
    text = f"O lucro líquido do Itaú em 2025 foi de {format_value(RESULTS['net_income'].value, 'BRL')}. Fonte: CVM"

    assert verify(text, [RESULTS["net_income"]]).ok


@pytest.mark.parametrize(
    "text",
    [
        "O lucro foi de R$ 45,85 bilhões.",
        "O lucro foi de R$ 45,8 bilhões.",  # rounded by the writer: still within half a unit
        "O lucro foi de R$ 46 bilhões.",  # rounded to the units shown: 45,849 is within 45,5 to 46,5
        "O lucro foi de R$ 45.849.000.000.",
        "O lucro foi de R$ 45849 milhões.",
        "O ROE foi de 21,32% em 2025.",
        "O ROE foi de 21,3%.",
        "O LPA da ação ON foi de R$ 4,05.",
        "Em 31/12/2025, o patrimônio líquido era de R$ 215,08 bilhões (conta 2.08, versão 2).",
    ],
)
def test_correct_phrasings_are_accepted(text):
    assert verify(text, list(RESULTS.values())).ok, verify(text, list(RESULTS.values()))


@pytest.mark.parametrize(
    "text",
    [
        "O lucro foi de R$ 45,86 bilhões.",  # one digit off
        "O lucro foi de R$ 45,85 milhões.",  # wrong scale
        "O lucro foi de -R$ 45,85 bilhões.",  # wrong sign
        "O lucro foi de R$ 45,85 bilhões em 2024.",  # wrong year
        "O lucro foi de R$ 45,9 bilhões.",  # 45,9 does not round from 45,849 (limit is 45,85)
        "O lucro foi de R$ 47 bilhões.",
        "O ROE foi de 21,32 bilhões.",  # percent written as money
        "O lucro subiu 10%.",  # invented
        "O lucro foi de R$ 100 bilhões.",
    ],
)
def test_wrong_numbers_are_rejected(text):
    assert not verify(text, list(RESULTS.values())).ok


def test_an_unsigned_loss_matches_the_absolute_value_but_an_explicit_wrong_sign_does_not():
    loss = [RESULTS["loss"]]

    assert verify("Houve prejuízo de R$ 2,5 bilhões.", loss).ok
    assert verify("Resultado de -R$ 2,5 bilhões.", loss).ok
    assert not verify("Resultado de -R$ 2,5 bilhões.", [RESULTS["net_income"]]).ok


def test_the_verdict_names_the_unverified_number_and_year():
    verdict = verify("O lucro foi de R$ 99 bilhões em 2019.", [RESULTS["net_income"]])

    assert [n.excerpt for n in verdict.unverified] == ["R$ 99 bilhões"]
    assert verdict.unverified_years == (2019,)


def test_year_of_the_previous_period_is_allowed_when_it_is_a_source():
    growth = make(MetricName.YOY_GROWTH, "0.0883", "ratio")
    previous = growth.provenance[0].model_copy(
        update={"fiscal_year_end": date(2024, 12, 31), "ref_date": date(2025, 12, 31)}
    )
    growth = growth.model_copy(update={"provenance": [growth.provenance[0], previous]})

    assert verify("O lucro cresceu 8,83% de 2024 para 2025.", [growth]).ok
    assert not verify("O lucro cresceu 8,83% de 2023 para 2025.", [growth]).ok


def test_a_text_without_numbers_is_ok_and_no_results_means_any_number_fails():
    assert verify("Não encontrei dados para esse período.", []).ok
    assert not verify("O lucro foi de R$ 1 bilhão.", []).ok


# --- E8: mutation test ----------------------------------------------------------------------------------

TEMPLATES = [
    "O lucro líquido do Itaú em 2025 foi de {v}.",
    "Em 31/12/2025, segundo a CVM (versão 2, conta 3.11), o resultado foi {v}. Fonte: CVM",
    "1. Resultado: {v}\n2. Exercício: 2025",
    "Itaú Unibanco: {v} no exercício encerrado em 2025.",
]
CORRECT_ANSWERS = [
    template.format(v=format_value(result.value, result.unit))
    for template in TEMPLATES
    for key, result in RESULTS.items()
    if key != "loss"
]


def test_e8_one_hundred_mutants_are_all_rejected_and_correct_answers_raise_no_false_alarm():
    results = list(RESULTS.values())
    mutants = [m for answer in CORRECT_ANSWERS for m in mutate(answer)]
    survivors = [m for m in mutants if verify(m.text, results).ok]
    false_alarms = [a for a in CORRECT_ANSWERS if not verify(a, results).ok]

    assert len(mutants) >= 100
    assert survivors == [], [(m.kind, m.text) for m in survivors[:5]]
    assert false_alarms == []
    assert {m.kind for m in mutants} == {"digit", "scale", "sign", "year", "invent"}


def test_a_restated_value_may_be_quoted_with_its_original_and_nothing_else():
    """D-06: 'reapresentado' answers cite both numbers; a third number is still rejected."""
    restated = make(MetricName.TOTAL_ASSETS, "809300000000", "BRL").model_copy(
        update={"original_value": Decimal(805970000000)}
    )

    both = "O ativo total foi de R$ 809,30 bilhões (reapresentado; o original era R$ 805,97 bilhões)."
    wrong = "O ativo total foi de R$ 809,30 bilhões (reapresentado; o original era R$ 800,00 bilhões)."

    assert verify(both, [restated]).ok
    assert not verify(wrong, [restated]).ok
    assert not verify(
        "O original era R$ 805,97 bilhões.", [RESULTS["equity"]]
    ).ok  # no original on this result
