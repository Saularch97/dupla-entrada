"""Where a change happened, read from the statements and written by code.

    add_parts(items, question)          plan_metrics: the parts of the net income or debt, both years
    part_sentences(outcomes, question)  one sentence per company, added after the model's answer
    parts_shown(outcomes, question)     the results those sentences use, for the sources (RN-11)

In many filings the text explains the quarter and the year is only in tables, so the model rightly
says that the documents do not explain the year. The statements still say WHERE the year changed. They
do not say why, and the sentence says so. A split is used only when its parts add up exactly to the
total in both years; the first one in `SPLITS` that does is shown.
"""

import logging
from dataclasses import dataclass
from decimal import Decimal

from dupla_entrada.formatting import format_value
from dupla_entrada.graph.change import asks_about_the_year
from dupla_entrada.graph.state import MetricOutcome, PlanItem


@dataclass(frozen=True)
class Split:
    total: str
    intro: str
    outro: str
    parts: dict[str, str]  # metric -> how the sentence names it


_DRE = ("Na demonstração de resultados", "o resultado mudou")
_BPP = ("No balanço", "a dívida mudou")
_TAX = {
    "income_tax": "a linha de imposto de renda e contribuição social (negativa quando é despesa)",
    "discontinued_operations": "o resultado de operações descontinuadas",
}
_DEBENTURES_AND_LEASES = {
    "debt_debentures": "o saldo de debêntures",
    "debt_leases": "o passivo de arrendamento",
}
SPLITS = (
    Split("net_income", *_DRE, {
        "operating_result": "o resultado operacional (antes do resultado financeiro e dos impostos)",
        "financial_result": "o resultado financeiro",
        **_TAX,
    }),
    # banks: the plan drops the parts above, which do not apply to them, and keeps these
    Split("net_income", *_DRE, {
        "intermediation_result": "o resultado bruto de intermediação financeira",
        "other_operating_result": "a linha de outras receitas e despesas operacionais (serviços, pessoal, administrativas e, em alguns bancos, provisão para perdas de crédito)",
        **_TAX,
    }),
    Split("gross_debt", *_BPP, {
        "debt_local_currency": "o saldo de empréstimos e financiamentos em moeda nacional",
        "debt_foreign_currency": "o saldo de empréstimos e financiamentos em moeda estrangeira",
        **_DEBENTURES_AND_LEASES,
    }),
    # some companies do not split the loans by currency
    Split("gross_debt", *_BPP, {
        "debt_loans": "o saldo de empréstimos e financiamentos",
        **_DEBENTURES_AND_LEASES,
    }),
    # or give only the two totals
    Split("gross_debt", *_BPP, {
        "debt_current": "a parcela de curto prazo (passivo circulante)",
        "debt_non_current": "a parcela de longo prazo (passivo não circulante)",
    }),
)  # fmt: skip
TOTALS = {split.total for split in SPLITS}
PARTS = {part for split in SPLITS for part in split.parts}

logger = logging.getLogger(__name__)

Statement = dict[str, dict]  # metric -> result
Change = tuple[str, dict, dict]  # how the part is named, before, after


def _year_asked(years: set[int]) -> int | None:
    """One year, or two in a row ("de 2024 para 2025"). Anything else has no single change to split."""
    last = max(years)
    return last if years <= {last, last - 1} else None


def _years_asked(items: list[PlanItem]) -> dict[tuple[int, str], int]:
    """(company, total) -> the year the user asked about."""
    years: dict[tuple[int, str], set[int]] = {}
    for item in items:
        if item.get("auto"):
            continue
        growth = item["metric"] == "yoy_growth"
        metric = (item.get("base_metric") or "") if growth else item["metric"]
        if metric in TOTALS:
            years.setdefault((item["cvm_code"], metric), set()).add(item["fiscal_year"])
    asked = {target: _year_asked(found) for target, found in years.items()}
    return {target: year for target, year in asked.items() if year is not None}


def add_parts(items: list[PlanItem], question: str) -> list[PlanItem]:
    if not asks_about_the_year(question):
        return []
    planned = {(i["cvm_code"], i["metric"], i["fiscal_year"]) for i in items}
    added: list[PlanItem] = []
    for (code, total), last in _years_asked(items).items():
        # a dict keeps the order and drops the parts two splits share
        parts = dict.fromkeys(p for s in SPLITS if s.total == total for p in s.parts)
        added += [
            {"cvm_code": code, "metric": part, "fiscal_year": year, "auto": True}
            for year in (last, last - 1)
            for part in parts
            if (code, part, year) not in planned
        ]
    return added


def _statement(
    outcomes: list[MetricOutcome], code: int, year: int, split: Split
) -> Statement | None:
    """The total and its parts, or None unless each is there once, all from one filing and scope, and they add up exactly."""
    found: Statement = {}
    for o in outcomes:
        request, result = o.get("request"), o.get("result")
        if not request or not result:
            continue
        name = request["metric"]
        if (request["cvm_code"], request["fiscal_year"]) != (code, year):
            continue
        if name != split.total and name not in split.parts:
            continue
        if name in found:
            return None  # two values for one line: refuse to pick
        found[name] = result
    if len(found) != len(split.parts) + 1:
        return None
    filings = {(r["doc_id"], r["fiscal_year_end"], r["scope"]) for r in found.values()}
    if len(filings) != 1:
        return None
    total = sum((Decimal(found[p]["value"]) for p in split.parts), Decimal(0))
    return found if total == Decimal(found[split.total]["value"]) else None


def _changes(split: Split, before: Statement, after: Statement) -> list[Change]:
    """The part that moved most in the direction of the total, then the one that moved most against
    it, if it took back at least half. Empty when there is nothing to tell."""
    used = [p for p in split.parts if any(Decimal(s[p]["value"]) for s in (before, after))]  # fmt: skip
    if len(used) < 2:
        return []  # one line is the whole total: naming it says nothing
    moved = {
        name: Decimal(after[name]["value"]) - Decimal(before[name]["value"])
        for name in (split.total, *split.parts)
    }
    if moved[split.total] == 0:
        return []
    sign = 1 if moved[split.total] > 0 else -1
    ranked = sorted(split.parts, key=lambda name: moved[name] * sign, reverse=True)
    main, against = ranked[0], ranked[-1]
    shown = [main]
    if -moved[against] * sign * 2 >= moved[main] * sign:
        shown.append(against)
    return [(split.parts[name], before[name], after[name]) for name in shown]


def _told(
    outcomes: list[MetricOutcome], question: str
) -> list[tuple[Split, list[Change]]]:
    """Per company and total asked, the first split that adds up in both years."""
    if not asks_about_the_year(question):
        return []
    asked = _years_asked([o["request"] for o in outcomes if o.get("request")])
    told = []
    for (code, total), year in asked.items():
        for split in SPLITS:
            if split.total != total:
                continue
            before = _statement(outcomes, code, year - 1, split)
            after = _statement(outcomes, code, year, split)
            if not before or not after:
                continue
            if before[total]["scope"] != after[total]["scope"]:
                continue
            if changes := _changes(split, before, after):
                told.append((split, changes))
                break
    return told


def _from_to(change: Change) -> str:
    name, before, after = change
    old, new = (
        f"{format_value(Decimal(r['value']), r['unit'])} ({r['fiscal_year_end'][:4]})"
        for r in (before, after)
    )
    return f"{name}, de {old} para {new}"


def _parts_were_requested(outcomes: list[MetricOutcome]) -> bool:
    return any(
        o["request"]["metric"] in PARTS and o["request"].get("auto")
        for o in outcomes
        if o.get("request")
    )


def part_sentences(outcomes: list[MetricOutcome], question: str) -> str:
    told = _told(outcomes, question)
    if not told and _parts_were_requested(outcomes):
        logger.warning(
            "change parts left out: a line is missing, they do not add up, or no change"
        )
    companies = {changes[0][2]["cvm_code"] for _, changes in told}
    lines = []
    for split, (main, *against) in told:
        of = f" da {main[2]['company_name']}" if len(companies) > 1 else ""
        lines.append(
            f"{split.intro}{of}, o que mais contribuiu para essa variação foi {_from_to(main)}."
        )
        lines += [
            f"Na direção contrária, pesou {_from_to(other)}." for other in against
        ]
    if told:
        where = " e ".join(dict.fromkeys(split.outro for split, _ in told))
        lines.append(f"Isso mostra onde {where}, não o motivo.")
    return " ".join(lines)


def parts_shown(outcomes: list[MetricOutcome], question: str) -> list[dict]:
    """The results behind those sentences."""
    return [
        result
        for _, changes in _told(outcomes, question)
        for _, before, after in changes
        for result in (after, before)
    ]
