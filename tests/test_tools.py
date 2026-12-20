"""Tests for the numeric tools, the formatter and the CLI (card F1-11, RN-11, RN-13).

Parser and formatter are pure. Tool tests use the throw-away schema of test_metrics. The last tests use the real database.
"""

import json
from decimal import Decimal

import psycopg
import pytest
from test_metrics import NON_FIN, YEAR_END, add_doc, conn  # noqa: F401  (fixture reused)

from dupla_entrada.cli import ParseError, answer, parse_question
from dupla_entrada.config import settings
from dupla_entrada.formatting import format_brl, format_value, pt_number
from dupla_entrada.tools import core
from dupla_entrada.tools.lc import build_tools
from dupla_entrada.tools.schemas import MetricName, NumericResult, Scope

# --- pure: question parser and formatter -------------------------------------------------


@pytest.mark.parametrize(
    ("question", "metric", "year", "company"),
    [
        ("lucro líquido do Itaú em 2025", MetricName.NET_INCOME, 2025, "itau"),
        (
            "Qual foi a receita da Petrobras em 2024?",
            MetricName.REVENUE,
            2024,
            "petrobras",
        ),
        (
            "patrimônio líquido do Banco do Brasil em 2025",
            MetricName.EQUITY,
            2025,
            "banco do brasil",
        ),
        ("lucro por ação da Vale em 2025", MetricName.EPS, 2025, "vale"),
        ("ROE da WEG em 2025", MetricName.ROE, 2025, "weg"),
    ],
)
def test_parse_question(question, metric, year, company):
    parsed = parse_question(question)

    assert (parsed.metric, parsed.fiscal_year, parsed.company_text) == (
        metric,
        year,
        company,
    )


def test_lucro_por_acao_is_not_mistaken_for_lucro_liquido():
    assert parse_question("lucro por ação do Itaú em 2025").metric is MetricName.EPS


def test_growth_question_sets_the_base_metric():
    parsed = parse_question("crescimento do lucro da Ambev em 2025")

    assert (parsed.metric, parsed.base_metric) == (
        MetricName.YOY_GROWTH,
        MetricName.NET_INCOME,
    )


def test_scope_is_only_set_when_the_user_says_it():
    assert (
        parse_question("lucro líquido individual da Vale em 2025").scope
        is Scope.INDIVIDUAL
    )
    assert parse_question("lucro líquido da Vale em 2025").scope is None


@pytest.mark.parametrize(
    "question",
    ["lucro líquido da Vale", "como está a Vale em 2025", "lucro líquido em 2025"],
)
def test_incomplete_questions_say_what_is_missing(question):
    with pytest.raises(ParseError):
        parse_question(question)


def test_pt_number_and_currency_formatting():
    assert pt_number(Decimal("12345.678")) == "12.345,68"
    assert format_brl(Decimal(45849000000)) == "R$ 45,85 bilhões"
    assert format_brl(Decimal(1000000)) == "R$ 1,00 milhão"
    assert format_brl(Decimal(-2500000000)) == "-R$ 2,50 bilhões"
    assert format_brl(Decimal(950)) == "R$ 950,00"
    assert format_value(Decimal("0.2132"), "ratio") == "21,32%"
    assert format_value(Decimal("4.05"), "BRL_per_share") == "R$ 4,05 por ação"


# --- tools on the isolated schema -----------------------------------------------------------


def add_company_with_alias(connection, code, name, status="ATIVO"):
    connection.execute(
        "INSERT INTO company (cvm_code, cnpj, legal_name, status, plan_type) VALUES (%s, %s, %s, %s, 'non_financial')",
        (code, f"0{code}", name, status),
    )
    connection.execute(
        "INSERT INTO company_alias VALUES (%s, %s, 'legal_name')", (code, name)
    )
    connection.commit()


@pytest.mark.integration
def test_get_metric_returns_json_with_provenance_and_no_float(conn):  # noqa: F811
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    response = core.get_metric(conn, 1, MetricName.NET_INCOME, 2025)

    result = response["results"][0]
    assert (
        result["value"] == "100.0000000000"
    )  # a string: Decimal never becomes a float
    assert result["attribution"] == "Fonte: CVM"
    assert {
        "doc_id",
        "version",
        "fiscal_year_end",
        "scope",
        "statement",
        "account_code",
        "source_file",
    } <= result["provenance"][0].keys()
    json.dumps(response)  # must be serializable as is
    assert NumericResult.model_validate(result).value == Decimal(100)


@pytest.mark.integration
def test_year_means_the_fiscal_year_that_ends_in_it(conn):  # noqa: F811
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    response = core.get_metric(conn, 1, MetricName.NET_INCOME, 2025)

    assert response["results"][0]["fiscal_year_end"] == "2025-12-31"


@pytest.mark.integration
def test_unknown_period_company_and_account_are_structured_errors_not_exceptions(conn):  # noqa: F811
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    assert (
        core.get_metric(conn, 1, MetricName.NET_INCOME, 2019)["type"]
        == "PeriodNotFound"
    )
    assert (
        core.get_metric(conn, 999, MetricName.NET_INCOME, 2025)["type"]
        == "CompanyNotFound"
    )
    assert (
        core.get_metric(conn, 1, MetricName.CASH, 2025)["type"] == "AccountNotFound"
    )  # no BPA loaded
    assert set(core.get_metric(conn, 1, MetricName.CASH, 2025)) == {
        "error",
        "type",
        "suggestion",
        "options",
    }


@pytest.mark.integration
def test_metric_outside_the_plan_type_returns_the_suggestion(conn):  # noqa: F811
    add_doc(
        conn,
        20,
        2,
        1,
        "consolidated",
        [("DRE", "3.11", "Lucro ou Prejuízo Líquido", "50")],
    )

    error = core.get_metric(conn, 2, MetricName.NET_MARGIN, 2025)

    assert (error["type"], error["suggestion"]) == ("MetricNotApplicable", "roe")


@pytest.mark.integration
def test_ambiguous_company_returns_the_options_and_never_picks(conn):  # noqa: F811
    add_company_with_alias(conn, 31, "LOCALIZA RENT A CAR S.A.")
    add_company_with_alias(conn, 32, "LOCALIZA FLEET S.A.")

    response = core.resolve_company(conn, "Localiza")

    assert response["decision"] == "ambiguous"
    assert {o["cvm_code"] for o in response["options"]} == {31, 32}
    assert response["company"] is None


@pytest.mark.integration
def test_resolve_company_resolved_and_not_found(conn):  # noqa: F811
    add_company_with_alias(conn, 33, "VALE S.A.")

    assert core.resolve_company(conn, "Vale")["company"]["cvm_code"] == 33
    assert (
        core.resolve_company(conn, "Empresa Inexistente XYZ")["decision"] == "not_found"
    )


@pytest.mark.integration
def test_eps_returns_one_result_per_class(conn):  # noqa: F811
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)

    results = core.get_metric(conn, 1, MetricName.EPS, 2025)["results"]

    assert [(r["label"], r["unit"]) for r in results] == [
        ("ON", "BRL_per_share"),
        ("PN", "BRL_per_share"),
    ]


@pytest.mark.integration
def test_list_periods_shows_version_and_scopes(conn):  # noqa: F811
    add_doc(conn, 10, 1, 1, "consolidated", NON_FIN)
    add_doc(conn, 11, 1, 2, "consolidated", NON_FIN)

    periods = core.list_periods(conn, 1)["periods"]

    assert len(periods) == 1  # one current document per fiscal year
    assert (periods[0]["version"], periods[0]["is_restated"], periods[0]["scopes"]) == (
        2,
        True,
        ["consolidated"],
    )
    assert core.list_periods(conn, 999)["type"] == "CompanyNotFound"


@pytest.mark.integration
def test_cli_answer_on_the_isolated_schema(conn):  # noqa: F811
    add_company_with_alias(conn, 34, "EMPRESA TESTE S.A.")
    add_doc(conn, 40, 34, 1, "consolidated", NON_FIN)

    text = answer(conn, "lucro líquido da Empresa Teste em 2025")

    assert "R$ 100,00" in text
    assert "versão do documento: 1" in text
    assert text.endswith("Fonte: CVM")


# --- LangChain tools: what the model sees ---------------------------------------------------


def test_langchain_tools_expose_names_enums_and_descriptions():
    tools = {t.name: t for t in build_tools("postgresql://unused")}

    assert set(tools) == {
        "resolve_company",
        "get_metric",
        "list_periods",
        "get_audit_report",
        "search_documents",
    }
    schema = tools["get_metric"].args_schema.model_json_schema()  # type: ignore[union-attr]
    assert "net_income" in json.dumps(
        schema
    )  # the metric is an enum, the model cannot invent one
    assert schema["properties"]["fiscal_year"]["type"] == "integer"
    assert all(len(t.description) > 30 for t in tools.values())


# --- real database --------------------------------------------------------------------------


@pytest.mark.integration
def test_milestone_m1_the_cli_answers_itau_with_value_period_scope_version_and_source():
    with psycopg.connect(settings.database_url) as real:
        if real.execute("SELECT count(*) FROM dfp_account").fetchone()[0] < 1_000_000:  # type: ignore[index]
            pytest.skip("load the 2025 DFP first")
        text = answer(real, "lucro líquido do Itaú em 2025")

    assert "R$ 45,85 bilhões" in text
    assert "2025-12-31" in text
    assert "consolidated" in text
    assert "versão do documento: 2" in text
    assert "dfp_cia_aberta_DRE_con_2025.csv" in text
    assert "Fonte: CVM" in text


def test_stopwords_are_only_stripped_at_the_edges_of_the_company_name():
    """Regression found by E4: 'Argo Transmissão de Energia' lost its 'de' and no longer matched exactly."""
    parsed = parse_question("lucro líquido da Argo Transmissão de Energia S/A em 2025")

    assert parsed.company_text == "argo transmissao de energia s/a"
