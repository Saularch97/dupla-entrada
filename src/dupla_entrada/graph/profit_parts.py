"""Where a change of the net income happened, read from the income statement and written by code.

    add_profit_parts(items, question)   plan_metrics: the four parts of the profit, for both years
    profit_sentences(outcomes, ...)     one sentence per company, added after the model's answer
    parts_shown(outcomes, ...)          the results those sentences use, for the sources (RN-11)

net income = operating result + financial result + income tax + discontinued operations. In many
filings the text explains the quarter and the year is only in tables, so the model rightly says that
the documents do not explain the year. The statement still says WHERE the year changed. It does not say
why, and the sentence says so. Banks have another account plan: nothing is added for them.
"""

from decimal import Decimal

from dupla_entrada.formatting import format_value
from dupla_entrada.graph.change import asks_about_the_year
from dupla_entrada.graph.state import MetricOutcome, PlanItem

PARTS = {
    "operating_result": "o resultado operacional (antes do resultado financeiro e dos impostos)",
    "financial_result": "o resultado financeiro",
    "income_tax": "a linha de imposto de renda e contribuição social (negativa quando é despesa)",
    "discontinued_operations": "o resultado de operações descontinuadas",
}
TOTAL = "net_income"


def _year_asked(years: set[int]) -> int | None:
    """One year, or two in a row ("de 2024 para 2025"). Anything else has no single change to split."""
    last = max(years)
    return last if years <= {last, last - 1} else None


def _years_asked(items: list[PlanItem]) -> dict[int, int]:
    """Company -> the year whose net income the user asked about."""
    years: dict[int, set[int]] = {}
    for item in items:
        if item.get("auto"):
            continue
        growth_of = item.get("base_metric") if item["metric"] == "yoy_growth" else None
        if TOTAL in (item["metric"], growth_of):
            years.setdefault(item["cvm_code"], set()).add(item["fiscal_year"])
    asked = {code: _year_asked(found) for code, found in years.items()}
    return {code: year for code, year in asked.items() if year is not None}


def add_profit_parts(items: list[PlanItem], question: str) -> list[PlanItem]:
    if not asks_about_the_year(question):
        return []
    return [
        {"cvm_code": code, "metric": part, "fiscal_year": year, "auto": True}
        for code, last in _years_asked(items).items()
        for year in (last, last - 1)
        for part in PARTS
    ]


def _statement(
    outcomes: list[MetricOutcome], code: int, year: int
) -> dict[str, dict] | None:
    """The total and its parts, or None unless all are there, in one scope, and add up exactly."""
    found = {
        o["request"]["metric"]: o["result"]
        for o in outcomes
        if o.get("request")
        and o.get("result")
        and o["request"]["cvm_code"] == code
        and o["request"]["fiscal_year"] == year
        and o["request"]["metric"] in (TOTAL, *PARTS)
    }
    if len(found) != len(PARTS) + 1 or len({r["scope"] for r in found.values()}) != 1:
        return None
    total = sum((Decimal(found[p]["value"]) for p in PARTS), Decimal(0))
    return found if total == Decimal(found[TOTAL]["value"]) else None


def _main_parts(
    outcomes: list[MetricOutcome], question: str
) -> list[list[tuple[str, dict, dict]]]:
    """Per company, (part, before, after) of the part that moved most in the direction of the net
    income, then of the one that moved most against it, if it took back at least half."""
    if not asks_about_the_year(question):
        return []
    asked = _years_asked([o["request"] for o in outcomes if o.get("request")])
    companies = []
    for code, year in asked.items():
        before = _statement(outcomes, code, year - 1)
        after = _statement(outcomes, code, year)
        if not before or not after or before[TOTAL]["scope"] != after[TOTAL]["scope"]:
            continue
        moved = {
            name: Decimal(after[name]["value"]) - Decimal(before[name]["value"])
            for name in (TOTAL, *PARTS)
        }
        if moved[TOTAL] == 0:
            continue
        sign = 1 if moved[TOTAL] > 0 else -1
        ranked = sorted(PARTS, key=lambda name: moved[name] * sign, reverse=True)
        main, against = ranked[0], ranked[-1]
        shown = [main]
        if -moved[against] * sign * 2 >= moved[main] * sign:
            shown.append(against)
        companies.append([(name, before[name], after[name]) for name in shown])
    return companies


def _change(part: str, before: dict, after: dict) -> str:
    old, new = (
        f"{format_value(Decimal(r['value']), r['unit'])} ({r['fiscal_year_end'][:4]})"
        for r in (before, after)
    )
    return f"{PARTS[part]}, de {old} para {new}"


def profit_sentences(outcomes: list[MetricOutcome], question: str) -> str:
    companies = _main_parts(outcomes, question)
    lines = []
    for main, *against in companies:
        of = f" da {main[2]['company_name']}" if len(companies) > 1 else ""
        lines.append(
            f"Na demonstração de resultados{of}, a linha que mais contribuiu para essa variação foi "
            f"{_change(*main)}."
        )
        lines += [
            f"Na direção contrária, pesou {_change(*other)}." for other in against
        ]
    if lines:
        lines.append("Isso mostra onde o resultado mudou, não o motivo.")
    return " ".join(lines)


def parts_shown(outcomes: list[MetricOutcome], question: str) -> list[dict]:
    """The results behind those sentences."""
    return [
        result
        for company in _main_parts(outcomes, question)
        for _, before, after in company
        for result in (after, before)
    ]
