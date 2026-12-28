"""Tests for the metrics layer (card F1-10, RN-05/06/09/10).

Part 1 is pure (fixture accounts, no database). Part 2 uses a throw-away schema.
Part 3 runs on the real database and checks against the raw ZIP with independent code (no metrics import).
"""

import csv
import io
import uuid
import zipfile
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.metrics.definitions import (
    BASIC_METRICS,
    DEFINITIONS,
    DERIVED_PLAN_TYPES,
    SUGGESTIONS,
    eps_selector,
    equity_selector,
    net_income_selector,
)
from dupla_entrada.metrics.model import (
    Account,
    AccountNotFound,
    AmbiguousAccount,
    CompanyNotFound,
    MetricNotApplicable,
    PeriodNotFound,
    UndefinedMetric,
    UnknownMetric,
)
from dupla_entrada.metrics.service import (
    calculate,
    calculate_eps,
    growth,
    ratio,
    sync_definitions,
)

YEAR_END = date(2025, 12, 31)

# --- Part 1: pure ----------------------------------------------------------------


def acc(code: str, name: str, value: str = "1", statement: str = "DRE") -> Account:
    return Account(
        1,
        1,
        YEAR_END,
        YEAR_END,
        "consolidated",
        statement,
        code,
        name,
        Decimal(value),
        "f.csv",
    )


def dre(*pairs: tuple[str, str]) -> list[Account]:
    return [acc(code, name) for code, name in pairs]


def test_net_income_is_the_level_2_account_before_3_99_whatever_its_code():
    petrobras_like = dre(
        ("3.01", "Receita"),
        ("3.10", "Op. descontinuadas"),
        ("3.11", "Lucro/Prejuízo Consolidado"),
        ("3.99", "Lucro por Ação"),
    )
    itau_like = dre(
        ("3.01", "Receitas"),
        ("3.08", "Resultado"),
        ("3.09", "Lucro/Prejuízo Consolidado"),
        ("3.99", "Lucro por Ação"),
    )

    assert net_income_selector(petrobras_like)[0].account_code == "3.11"
    assert net_income_selector(itau_like)[0].account_code == "3.09"


def test_net_income_ignores_sub_accounts_and_the_eps_block():
    accounts = dre(
        ("3.11", "Lucro/Prejuízo"),
        ("3.11.01", "Atribuído aos sócios"),
        ("3.99", "EPS"),
        ("3.99.01.01", "ON"),
    )

    assert net_income_selector(accounts)[0].account_code == "3.11"


def test_net_income_refuses_when_the_last_line_is_not_a_profit_line():
    """The rule is a position: if the name says otherwise, the plan is different and we must not guess."""
    with pytest.raises(AccountNotFound):
        net_income_selector(
            dre(
                ("3.01", "Receita"),
                ("3.05", "Resultado Antes dos Tributos"),
                ("3.99", "EPS"),
            )
        )


def test_net_income_with_no_level_2_accounts_is_an_error_not_none():
    with pytest.raises(AccountNotFound):
        net_income_selector([])


def test_equity_matches_by_name_at_level_2_whatever_the_code():
    for code in ("2.03", "2.07", "2.08"):
        accounts = [
            acc("2", "Passivo Total", statement="BPP"),
            acc(code, "Patrimônio Líquido Consolidado", statement="BPP"),
        ]
        assert equity_selector(accounts)[0].account_code == code


def test_equity_ignores_deeper_accounts_and_refuses_two_candidates():
    deeper = [acc("2.03.01", "Patrimônio Líquido dos Sócios", statement="BPP")]
    two = [
        acc("2.03", "Patrimônio Líquido", statement="BPP"),
        acc("2.05", "Patrimônio Líquido", statement="BPP"),
    ]

    with pytest.raises(AccountNotFound):
        equity_selector(deeper)
    with pytest.raises(AmbiguousAccount):
        equity_selector(two)


def test_eps_returns_one_account_per_class_in_code_order_and_skips_the_parent():
    accounts = dre(
        ("3.99.01", "Lucro Básico"),
        ("3.99.01.02", "ON"),
        ("3.99.01.01", "PNA"),
        ("3.99.02.01", "ON diluído"),
    )

    assert [a.account_name for a in eps_selector(accounts)] == [
        "PNA",
        "ON",
    ]  # by code, labels come from the data


def test_eps_leaves_out_a_class_filed_as_zero_and_keeps_a_loss():
    accounts = [
        acc("3.99.01.01", "PNA", "0"),
        acc("3.99.01.02", "ON", "-5.59"),
    ]

    assert [a.account_name for a in eps_selector(accounts)] == ["ON"]


def test_eps_with_every_class_zero_is_not_available_never_zero():
    with pytest.raises(AccountNotFound, match="not reported"):
        eps_selector([acc("3.99.01.01", "ON", "0"), acc("3.99.01.02", "PN", "0.00")])


def test_eps_without_classes_is_an_error():
    with pytest.raises(AccountNotFound):
        eps_selector(dre(("3.99.01", "Lucro Básico")))


def test_gross_debt_needs_both_parts():
    select = DEFINITIONS["gross_debt", "non_financial"].selector
    both = [
        acc("2.01.04", "Empréstimos e Financiamentos", "10", "BPP"),
        acc("2.02.01", "Empréstimos e Financiamentos", "5", "BPP"),
    ]

    assert sum(a.value for a in select(both)) == Decimal(15)
    with pytest.raises(AccountNotFound):
        select(both[:1])  # a missing part must never become a smaller sum


def test_by_code_checks_the_name_too():
    """Same code, different meaning at another kind of company: the name must match too."""
    select = DEFINITIONS["cash", "non_financial"].selector

    with pytest.raises(AccountNotFound):
        select([acc("1.01.01", "Outra coisa", statement="BPA")])


def test_ratio_and_growth_are_exact_decimals():
    assert ratio(Decimal(1), Decimal(4), "x") == Decimal("0.25")
    assert growth(Decimal(150), Decimal(100)) == Decimal("0.5")
    assert growth(Decimal(-50), Decimal(-100)) == Decimal(
        "0.5"
    )  # a loss that halves is an improvement


def test_division_by_zero_is_an_explicit_error():
    with pytest.raises(UndefinedMetric):
        ratio(Decimal(1), Decimal(0), "net_margin")
    with pytest.raises(UndefinedMetric):
        growth(Decimal(1), Decimal(0))


def test_registry_covers_both_plan_types_and_suggestions_point_to_real_metrics():
    assert {"net_income", "equity", "cash", "total_assets", "eps"} <= {
        m for m, p in DEFINITIONS if p == "bank"
    }
    assert "gross_debt" not in {m for m, p in DEFINITIONS if p == "bank"}
    for suggestion in filter(None, SUGGESTIONS.values()):
        assert suggestion in BASIC_METRICS or suggestion in DERIVED_PLAN_TYPES


# --- Part 2: isolated schema --------------------------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection)
    for code, plan in ((1, "non_financial"), (2, "bank")):
        connection.execute(
            "INSERT INTO company (cvm_code, cnpj, legal_name, status, plan_type) VALUES (%s, %s, %s, 'ATIVO', %s)",
            (code, f"0{code}", f"CO {code}", plan),
        )
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(
            f"DROP SCHEMA {schema} CASCADE"
        )  # only the schema this test created
        admin.close()


def add_doc(conn, doc_id, cvm_code, version, scope, rows, *, previous_factor=None):
    """rows: (statement, code, name, value). Inserts the document and its accounts (and PENÚLTIMO if asked)."""
    conn.execute(
        "INSERT INTO dfp_document VALUES (%s, %s, %s, %s, 'DFP', %s, NULL)",
        (doc_id, cvm_code, YEAR_END, version, date(2026, 3, version)),
    )
    for statement, code, name, value in rows:
        for order, factor in (("latest", Decimal(1)), ("previous", previous_factor)):
            if factor is None:
                continue
            conn.execute(
                "INSERT INTO dfp_account (cvm_code, ref_date, version, statement, scope, period_order, account_code, account_name,"
                " original_value, scale, value_brl, fiscal_year_end, is_fixed_account, source_file)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'unit', %s, %s, true, 'f.csv')",
                (
                    cvm_code,
                    YEAR_END,
                    version,
                    statement,
                    scope,
                    order,
                    code,
                    name,
                    Decimal(value) * factor,
                    Decimal(value) * factor,
                    YEAR_END if order == "latest" else date(YEAR_END.year - 1, 12, 31),
                ),
            )
    conn.commit()


NON_FIN = [
    ("DRE", "3.01", "Receita de Venda de Bens e/ou Serviços", "1000"),
    ("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período", "100"),
    ("DRE", "3.99", "Lucro por Ação", "0"),
    ("DRE", "3.99.01.01", "ON", "2.5"),
    ("DRE", "3.99.01.02", "PN", "2.75"),
    ("BPP", "2.03", "Patrimônio Líquido Consolidado", "500"),
]


@pytest.mark.integration
def test_basic_and_derived_metrics_with_provenance(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN, previous_factor=Decimal("0.5"))

    income = calculate(conn, 1, "net_income", YEAR_END)
    assert (
        income.value,
        income.doc_id,
        income.version,
        income.scope,
        income.account_codes,
    ) == (Decimal(100), 10, 1, "consolidated", "3.11")
    assert income.fiscal_year_end == YEAR_END
    assert income.sources[0].source_file == "f.csv"
    assert calculate(conn, 1, "net_margin", YEAR_END).value == Decimal("0.1")
    assert calculate(conn, 1, "roe", YEAR_END).value == Decimal("0.2")
    assert calculate(
        conn, 1, "yoy_growth", YEAR_END, base_metric="net_income"
    ).value == Decimal(1)  # 100 vs 50


@pytest.mark.integration
def test_restatement_returns_the_value_of_the_current_version(conn):
    """Done-when item: v1 says 100, the restated v2 says 90. The answer must use v2 and cite it."""
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)
    restated = [(s, c, n, "90" if c == "3.11" else v) for s, c, n, v in NON_FIN]
    add_doc(conn, 11, 1, 2, "consolidated", restated)

    income = calculate(conn, 1, "net_income", YEAR_END)

    assert (income.value, income.version, income.doc_id) == (Decimal(90), 2, 11)


def add_next_year_doc(conn, doc_id, cvm_code, previous_values, latest_values=None):
    """A DFP of the year after YEAR_END: its PENÚLTIMO column holds YEAR_END (the restated figures)."""
    next_end = date(YEAR_END.year + 1, 12, 31)
    conn.execute(
        "INSERT INTO dfp_document VALUES (%s, %s, %s, 1, 'DFP', %s, NULL)",
        (doc_id, cvm_code, next_end, date(next_end.year + 1, 3, 1)),
    )
    for order, values, fiscal_end in (
        ("previous", previous_values, YEAR_END),
        ("latest", latest_values or {}, next_end),
    ):
        for (statement, code, name), value in values.items():
            conn.execute(
                "INSERT INTO dfp_account (cvm_code, ref_date, version, statement, scope, period_order, account_code,"
                " account_name, original_value, scale, value_brl, fiscal_year_end, is_fixed_account, source_file)"
                " VALUES (%s, %s, 1, %s, 'consolidated', %s, %s, %s, %s, 'unit', %s, %s, true, 'f.csv')",
                (
                    cvm_code,
                    next_end,
                    statement,
                    order,
                    code,
                    name,
                    Decimal(value),
                    Decimal(value),
                    fiscal_end,
                ),
            )
    conn.commit()


@pytest.mark.integration
def test_d06_the_next_year_document_overrides_the_value_of_the_year(conn):
    """Decision 53: the year's own DFP says 100, the next year's PENÚLTIMO column (restated) says 80: 80 wins."""
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)
    add_next_year_doc(
        conn,
        20,
        1,
        {
            ("DRE", "3.01", "Receita de Venda de Bens e/ou Serviços"): "1000",
            ("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período"): "80",
            ("DRE", "3.99", "Lucro por Ação"): "0",
        },
    )

    income = calculate(conn, 1, "net_income", YEAR_END)

    assert income.value == Decimal(80)
    assert (
        income.doc_id == 20
    )  # provenance points at the document that supplied the value
    assert income.fiscal_year_end == YEAR_END


@pytest.mark.integration
def test_d06_without_a_next_year_document_the_own_document_is_used(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    income = calculate(conn, 1, "net_income", YEAR_END)

    assert (income.value, income.doc_id) == (Decimal(100), 10)


@pytest.mark.integration
def test_d06_falls_back_per_statement_and_never_mixes_lines_inside_one_statement(conn):
    """The next-year document only carries the income statement: equity still comes from the year's own DFP,
    and net income comes entirely from the newer document (one statement never mixes two documents)."""
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)
    add_next_year_doc(
        conn, 20, 1, {("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período"): "80"}
    )

    equity = calculate(conn, 1, "equity", YEAR_END)
    income = calculate(conn, 1, "net_income", YEAR_END)

    assert (equity.value, equity.doc_id) == (Decimal(500), 10)
    assert (income.value, income.doc_id) == (Decimal(80), 20)


@pytest.mark.integration
def test_d06_flags_a_restated_value_with_the_original_and_not_an_unchanged_one(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)
    add_next_year_doc(
        conn,
        20,
        1,
        {
            (
                "DRE",
                "3.01",
                "Receita de Venda de Bens e/ou Serviços",
            ): "1000",  # unchanged
            ("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período"): "80",  # restated
            ("DRE", "3.99", "Lucro por Ação"): "0",
        },
    )

    income = calculate(conn, 1, "net_income", YEAR_END)
    revenue = calculate(conn, 1, "revenue", YEAR_END)

    assert (income.value, income.original_value) == (Decimal(80), Decimal(100))
    assert (revenue.value, revenue.original_value) == (Decimal(1000), None)


@pytest.mark.integration
def test_d06_no_flag_when_the_value_comes_from_its_own_document(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    assert calculate(conn, 1, "net_income", YEAR_END).original_value is None


@pytest.mark.integration
def test_d06_yoy_growth_compares_the_newest_value_of_both_years(conn):
    """2025: own DFP says 100, the 2026 DFP restates it to 80. 2024 is 50 (PENÚLTIMO of the 2025 DFP).
    Growth must use 80, not the superseded 100: (80 - 50) / 50 = 0.6."""
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN, previous_factor=Decimal("0.5"))
    add_next_year_doc(
        conn,
        20,
        1,
        {
            ("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período"): "80",
            ("DRE", "3.99", "Lucro por Ação"): "0",
        },
    )

    growth = calculate(conn, 1, "yoy_growth", YEAR_END, base_metric="net_income")

    assert growth.value == Decimal("0.6")


@pytest.mark.integration
def test_scope_defaults_to_consolidated_falls_back_to_individual_and_can_be_forced(
    conn,
):
    add_doc(conn, 10, 1, 1, "individual", NON_FIN)
    assert (
        calculate(conn, 1, "net_income", YEAR_END).scope == "individual"
    )  # RN-06: no consolidated exists

    consolidated = [(s, c, n, "300" if c == "3.11" else v) for s, c, n, v in NON_FIN]
    conn.execute(
        "DELETE FROM dfp_document"
    )  # replace the document with one that has both scopes
    conn.execute("DELETE FROM dfp_account")
    add_doc(conn, 12, 1, 1, "individual", NON_FIN)
    for statement, code, name, value in consolidated:
        conn.execute(
            "INSERT INTO dfp_account (cvm_code, ref_date, version, statement, scope, period_order, account_code, account_name, original_value,"
            " scale, value_brl, fiscal_year_end, is_fixed_account, source_file) VALUES (1, %s, 1, %s, 'consolidated', 'latest', %s, %s, %s,"
            " 'unit', %s, %s, true, 'f.csv')",
            (YEAR_END, statement, code, name, Decimal(value), Decimal(value), YEAR_END),
        )
    conn.commit()

    assert calculate(conn, 1, "net_income", YEAR_END).value == Decimal(300)
    assert calculate(
        conn, 1, "net_income", YEAR_END, scope="individual"
    ).value == Decimal(100)


@pytest.mark.integration
def test_eps_is_one_value_per_class_and_calculate_refuses_to_merge_them(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    by_class = calculate_eps(conn, 1, YEAR_END)

    assert [(v.label, v.value, v.unit) for v in by_class] == [
        ("ON", Decimal("2.5"), "BRL_per_share"),
        ("PN", Decimal("2.75"), "BRL_per_share"),
    ]
    with pytest.raises(UnknownMetric):
        calculate(conn, 1, "eps", YEAR_END)


@pytest.mark.integration
def test_not_applicable_metrics_suggest_the_equivalent(conn):
    add_doc(
        conn,
        20,
        2,
        1,
        "consolidated",
        [
            ("DRE", "3.11", "Lucro ou Prejuízo Líquido", "50"),
            ("BPP", "2.07", "Patrimônio Líquido", "400"),
        ],
    )

    with pytest.raises(MetricNotApplicable) as margin:
        calculate(conn, 2, "net_margin", YEAR_END)
    with pytest.raises(MetricNotApplicable) as revenue:
        calculate(conn, 2, "revenue", YEAR_END)

    assert margin.value.suggestion == "roe"
    assert revenue.value.suggestion == "financial_intermediation_income"
    assert calculate(conn, 2, "roe", YEAR_END).value == Decimal("0.125")


@pytest.mark.integration
def test_explicit_errors_never_none(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    with pytest.raises(CompanyNotFound):
        calculate(conn, 999, "net_income", YEAR_END)
    with pytest.raises(PeriodNotFound):
        calculate(conn, 1, "net_income", date(2020, 12, 31))
    with pytest.raises(PeriodNotFound):
        calculate(conn, 1, "net_income", YEAR_END, scope="individual")
    with pytest.raises(UnknownMetric):
        calculate(conn, 1, "ebitda", YEAR_END)
    with pytest.raises(AccountNotFound):
        calculate(
            conn, 1, "cash", YEAR_END
        )  # no BPA loaded: the account is missing, not zero


@pytest.mark.integration
def test_zero_revenue_and_negative_equity_are_undefined(conn):
    rows = [
        (s, c, n, "0" if c == "3.01" else "-5" if c == "2.03" else v)
        for s, c, n, v in NON_FIN
    ]
    add_doc(conn, 10, 1, 1, "consolidated", rows)

    with pytest.raises(UndefinedMetric):
        calculate(conn, 1, "net_margin", YEAR_END)
    with pytest.raises(UndefinedMetric):
        calculate(conn, 1, "roe", YEAR_END)


@pytest.mark.integration
def test_yoy_growth_with_a_zero_previous_value_is_undefined(conn):
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN, previous_factor=Decimal(0))

    with pytest.raises(UndefinedMetric):
        calculate(conn, 1, "yoy_growth", YEAR_END, base_metric="net_income")


@pytest.mark.integration
def test_sync_definitions_is_idempotent_and_versioned(conn):
    first = sync_definitions(conn)
    second = sync_definitions(conn)

    rows = conn.execute(
        "SELECT count(*), min(rule_version), max(rule_version) FROM metric_definition"
    ).fetchone()
    assert first == second == rows[0]
    assert (rows[1], rows[2]) == (1, 2)  # eps is at version 2 (decision 60)
    assert (
        conn.execute(
            "SELECT 1 FROM metric_definition WHERE metric = 'net_margin' AND plan_type = 'bank'"
        ).fetchone()
        is None
    )


# --- Part 3: real database and the raw ZIP ----------------------------------------------------

ZIP = Path("data/downloads/dfp_cia_aberta_2025.zip")
FIVE = {9512: "Petrobras", 19348: "Itaú", 1023: "BB", 4170: "Vale", 23264: "Ambev"}


def raw_net_income(cvm_code: int) -> Decimal:
    """Independent of the metrics layer: read the raw CSV, take the level-2 DRE line before 3.99, apply the scale."""
    with zipfile.ZipFile(ZIP) as archive:
        name = "dfp_cia_aberta_DRE_con_2025.csv"
        rows = list(
            csv.DictReader(
                io.TextIOWrapper(archive.open(name), encoding="latin-1"), delimiter=";"
            )
        )
    mine = [
        r for r in rows if int(r["CD_CVM"]) == cvm_code and r["ORDEM_EXERC"] == "ÚLTIMO"
    ]
    top_version = max(int(r["VERSAO"]) for r in mine)
    level2 = sorted(
        r["CD_CONTA"]
        for r in mine
        if int(r["VERSAO"]) == top_version
        and len(r["CD_CONTA"]) == 4
        and r["CD_CONTA"] != "3.99"
    )
    row = next(
        r
        for r in mine
        if r["CD_CONTA"] == level2[-1] and int(r["VERSAO"]) == top_version
    )
    return Decimal(row["VL_CONTA"]) * (1000 if row["ESCALA_MOEDA"] == "MIL" else 1)


@pytest.fixture
def real() -> Iterator[psycopg.Connection]:
    with psycopg.connect(settings.database_url) as connection:
        if (
            connection.execute("SELECT count(*) FROM dfp_account").fetchone()[0]
            < 1_000_000
        ):  # type: ignore[index]
            pytest.skip("load the 2025 DFP first")
        sync_definitions(connection)
        yield connection


@pytest.mark.integration
@pytest.mark.skipif(not ZIP.exists(), reason="the 2025 ZIP is not downloaded")
@pytest.mark.parametrize("cvm_code", list(FIVE))
def test_net_income_matches_the_raw_csv_for_the_five_checked_companies(real, cvm_code):
    assert calculate(real, cvm_code, "net_income", YEAR_END).value == raw_net_income(
        cvm_code
    )


@pytest.mark.integration
def test_restated_companies_return_the_current_version(real):
    restated = real.execute(
        "SELECT cvm_code, version FROM v_current_dfp_document WHERE is_restated AND ref_date = %s AND cvm_code IN (19348, 4170)",
        (YEAR_END,),
    ).fetchall()
    assert restated, "Itaú and Vale are restated in 2025"
    for cvm_code, version in restated:
        assert calculate(real, cvm_code, "net_income", YEAR_END).version == version


@pytest.mark.integration
def test_the_net_income_rule_holds_for_every_company_in_2025(real):
    """RN-09: the hypothesis, extended to the whole universe by an automatic test (F10)."""
    companies = real.execute(
        "SELECT cvm_code FROM v_current_dfp_document WHERE ref_date = %s", (YEAR_END,)
    ).fetchall()
    failures = []
    for (cvm_code,) in companies:
        try:
            calculate(real, cvm_code, "net_income", YEAR_END)
        except Exception as error:  # noqa: BLE001 (we want to list every failure, whatever it is)
            failures.append((cvm_code, repr(error)))
    assert failures == []
    assert len(companies) > 600


@pytest.mark.integration
def test_known_exceptions_fail_loudly_not_silently(real):
    """Dibens Leasing has no 'Venda de Bens' revenue at 3.01: the rule must say so."""
    with pytest.raises(AccountNotFound):
        calculate(real, 14214, "revenue", YEAR_END)
