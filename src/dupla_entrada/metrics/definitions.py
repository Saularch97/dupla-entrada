"""The metric registry (RN-09): pure selectors over a list of accounts, plus their versioned rules.

A selector takes the accounts of ONE statement and returns the accounts the metric is built from.
It never touches a database, so every rule is testable with fixture accounts.
Rules come from the account map spike (F1-09): see the vault note "Account map".
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from dupla_entrada.metrics.model import Account, AccountNotFound, AmbiguousAccount

Selector = Callable[[Sequence[Account]], tuple[Account, ...]]

PLAN_TYPES = ("bank", "non_financial")
LEVEL2_DRE = re.compile(r"^3\.\d{2}$")
LEVEL2_BPP = re.compile(r"^2\.\d{2}$")
EPS_BASIC_CLASS = re.compile(r"^3\.99\.01\.\d{2}$")


def _only(matches: list[Account], what: str) -> Account:
    if not matches:
        raise AccountNotFound(what)
    if len(matches) > 1:
        raise AmbiguousAccount(f"{what}: {[a.account_code for a in matches]}")
    return matches[0]


def _named(accounts: Sequence[Account], pattern: str) -> list[Account]:
    return [a for a in accounts if re.search(pattern, a.account_name, re.IGNORECASE)]


def by_code(code: str, name_pattern: str) -> Selector:
    """The account with this exact code, whose name also matches (guards against a different plan)."""

    def select(accounts: Sequence[Account]) -> tuple[Account, ...]:
        found = [a for a in _named(accounts, name_pattern) if a.account_code == code]
        return (_only(found, f"{code} /{name_pattern}/"),)

    return select


def sum_of(*selectors: Selector) -> Selector:
    """All the parts are required: a missing part is an error, never a smaller sum."""

    def select(accounts: Sequence[Account]) -> tuple[Account, ...]:
        return tuple(a for selector in selectors for a in selector(accounts))

    return select


def net_income_selector(accounts: Sequence[Account]) -> tuple[Account, ...]:
    """The level-2 income statement account immediately before 3.99 (code varies: 3.09, 3.11, 3.13)."""
    level2 = sorted(
        (
            a
            for a in accounts
            if LEVEL2_DRE.match(a.account_code) and a.account_code != "3.99"
        ),
        key=lambda a: a.account_code,
    )
    if not level2:
        raise AccountNotFound("no level-2 income statement account")
    last = level2[-1]
    if not re.search(r"lucro|preju", last.account_name, re.IGNORECASE):
        raise AccountNotFound(
            f"{last.account_code} is not a profit/loss line: {last.account_name!r}"
        )
    return (last,)


def dre_level2_named(name_pattern: str) -> Selector:
    """The level-2 income statement account with this name (insurers use other codes)."""

    def select(accounts: Sequence[Account]) -> tuple[Account, ...]:
        found = [
            a
            for a in _named(accounts, name_pattern)
            if LEVEL2_DRE.match(a.account_code)
        ]
        return (_only(found, f"level-2 DRE /{name_pattern}/"),)

    return select


def equity_selector(accounts: Sequence[Account]) -> tuple[Account, ...]:
    """The level-2 balance sheet (liabilities side) account named 'Patrimônio Líquido' (2.03 or 2.07...)."""
    found = [
        a
        for a in _named(accounts, r"patrim.nio l.quido")
        if LEVEL2_BPP.match(a.account_code)
    ]
    return (_only(found, "level-2 Patrimônio Líquido"),)


def eps_selector(accounts: Sequence[Account]) -> tuple[Account, ...]:
    """Basic EPS per share class (3.99.01.NN). The parent 3.99.01 is zero for most companies (F12).

    A class filed as 0,00 is a field the company left unfilled, not a result: it is left out, and
    when every class is zero the figure is not available (decision 60).
    """
    classes = sorted(
        (a for a in accounts if EPS_BASIC_CLASS.match(a.account_code)),
        key=lambda a: a.account_code,
    )
    if not classes:
        raise AccountNotFound("no per-class EPS account under 3.99.01")
    reported = tuple(a for a in classes if a.value != 0)
    if not reported:
        raise AccountNotFound(
            "EPS not reported: every share class is zero in the filing"
        )
    return reported


@dataclass(frozen=True)
class MetricDef:
    name: str
    plan_type: str
    statement: str  # BPA, BPP or DRE
    selector: Selector
    rule: str  # human-readable, stored in metric_definition
    unit: str = "BRL"
    combine: str = "single"  # 'single' | 'sum' | 'per_class'
    rule_version: int = 1
    notes: str = ""


def _both(
    name: str, statement: str, selector: Selector, rule: str, **kwargs: str
) -> list[MetricDef]:
    return [
        MetricDef(name, plan, statement, selector, rule, **kwargs)
        for plan in PLAN_TYPES
    ]  # type: ignore[arg-type]


_DEFINITIONS: list[MetricDef] = [
    MetricDef("net_income", "bank", "DRE", net_income_selector, "level-2 DRE account right before 3.99"),
    MetricDef("net_income", "non_financial", "DRE", net_income_selector, "level-2 DRE account right before 3.99"),
    MetricDef("revenue", "non_financial", "DRE", by_code("3.01", r"venda de bens"), "DRE 3.01 'Receita de Venda de Bens e/ou Serviços'"),
    MetricDef("financial_intermediation_income", "bank", "DRE", by_code("3.01", r"intermedia"), "DRE 3.01 'Receitas de Intermediação Financeira'", notes="Not comparable with revenue (F9)"),
    MetricDef("gross_profit", "non_financial", "DRE", by_code("3.03", r"^resultado bruto$"), "DRE 3.03 'Resultado Bruto'"),
    # net_income = these four, exactly (measured on every filing: decision 70; banks: 71)
    MetricDef("intermediation_result", "bank", "DRE", dre_level2_named(r"^resultado bruto (?:de )?intermedia"), "level-2 DRE account 'Resultado Bruto de Intermediação Financeira'"),
    MetricDef("other_operating_result", "bank", "DRE", dre_level2_named(r"^outras despesas.*operacionais$"), "level-2 DRE account 'Outras Despesas e Receitas Operacionais'", notes="Some banks report credit losses here, others in the intermediation result"),
    MetricDef("operating_result", "non_financial", "DRE", dre_level2_named(r"^resultado antes do resultado financeiro"), "level-2 DRE account 'Resultado Antes do Resultado Financeiro e dos Tributos'", notes="Code varies: 3.05, 3.07"),
    MetricDef("financial_result", "non_financial", "DRE", dre_level2_named(r"^resultado financeiro$"), "level-2 DRE account 'Resultado Financeiro'", notes="Code varies: 3.06, 3.08"),
    *_both("income_tax", "DRE", dre_level2_named(r"^imposto de renda e contribui"), "level-2 DRE account 'Imposto de Renda e Contribuição Social sobre o Lucro'", notes="Negative when it is an expense"),
    *_both("discontinued_operations", "DRE", dre_level2_named(r"^resultado l.quido d(?:e|as) opera..es descontinuadas$"), "level-2 DRE account 'Resultado Líquido de (das) Operações Descontinuadas'"),
    # three ways to split gross_debt (decision 71); each is the sum of the current and non-current lines
    *(
        MetricDef(name, "non_financial", "BPP", sum_of(by_code(f"2.01.04{code}", pattern), by_code(f"2.02.01{code}", pattern)),
                  f"BPP 2.01.04{code} + 2.02.01{code}", combine="sum", notes="Part of gross_debt")
        for name, code, pattern in (
            ("debt_local_currency", ".01.01", r"moeda nacional"),
            ("debt_foreign_currency", ".01.02", r"moeda estrangeira"),
            ("debt_loans", ".01", r"empr.stimos"),
            ("debt_debentures", ".02", r"deb.ntures"),
            ("debt_leases", ".03", r"arrendamento"),
        )
    ),
    MetricDef("debt_current", "non_financial", "BPP", by_code("2.01.04", r"empr.stimos"), "BPP 2.01.04 'Empréstimos e Financiamentos'", notes="Part of gross_debt"),
    MetricDef("debt_non_current", "non_financial", "BPP", by_code("2.02.01", r"empr.stimos"), "BPP 2.02.01 'Empréstimos e Financiamentos'", notes="Part of gross_debt"),
    *_both("total_assets", "BPA", by_code("1", r"ativo total"), "BPA 1 'Ativo Total'"),
    *_both("total_liabilities", "BPP", by_code("2", r"passivo total"), "BPP 2 'Passivo Total' (includes equity: it equals total assets)"),
    *_both("equity", "BPP", equity_selector, "level-2 BPP account named 'Patrimônio Líquido'", notes="Code varies: 2.03, 2.05, 2.07, 2.08"),
    MetricDef("cash", "non_financial", "BPA", by_code("1.01.01", r"caixa"), "BPA 1.01.01 'Caixa e Equivalentes de Caixa'"),
    MetricDef("cash", "bank", "BPA", by_code("1.01", r"caixa"), "BPA 1.01 'Caixa e Equivalentes de Caixa'"),
    MetricDef(
        "gross_debt", "non_financial", "BPP",
        sum_of(by_code("2.01.04", r"empr.stimos"), by_code("2.02.01", r"empr.stimos")),
        "BPP 2.01.04 + 2.02.01 'Empréstimos e Financiamentos'", combine="sum",
        notes="A company without both accounts has no gross_debt: not available, never zero",
    ),
    *_both("eps", "DRE", eps_selector, "DRE 3.99.01.NN basic EPS, one value per share class; a class filed as zero is not reported", unit="BRL_per_share", combine="per_class", rule_version=2),
]  # fmt: skip

DEFINITIONS: dict[tuple[str, str], MetricDef] = {
    (d.name, d.plan_type): d for d in _DEFINITIONS
}
BASIC_METRICS = frozenset(name for name, _ in DEFINITIONS)

# Derived metrics (computed from basic ones in service.py) and the plan types they support.
DERIVED_PLAN_TYPES: dict[str, tuple[str, ...]] = {
    "net_margin": ("non_financial",),
    "roe": PLAN_TYPES,
    "yoy_growth": PLAN_TYPES,
}
DERIVED_RULES = {
    "net_margin": "net_income / revenue, same period",
    "roe": "net_income / equity at period end (not the average): chosen for simplicity, stated in the answer",
    "yoy_growth": "(this year - previous year) / |previous year|, previous year from the PENÚLTIMO column of the same document",
}

# RN-10: when a metric does not apply, the closest equivalent (None = no equivalent).
SUGGESTIONS: dict[tuple[str, str], str | None] = {
    ("net_margin", "bank"): "roe",
    ("revenue", "bank"): "financial_intermediation_income",
    ("financial_intermediation_income", "non_financial"): "revenue",
    ("gross_profit", "bank"): None,
    ("gross_debt", "bank"): None,
    ("operating_result", "bank"): None,
    ("financial_result", "bank"): None,
}
