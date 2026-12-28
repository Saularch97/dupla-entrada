"""The `coverage` node: the companies and years the app can answer about."""

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.graph.build import after_classify, build_graph
from dupla_entrada.graph.classify import classify_node
from dupla_entrada.graph.coverage import (
    COMPANIES_LIST_QUERY,
    Coverage,
    coverage_node,
    db_coverage_reader,
    format_coverage,
)
from dupla_entrada.graph.fake_llm import FakeLLM

NAMES = ["AMBEV S.A.", "VALE S.A."]
COVERED = Coverage(NAMES, (2024, 2025), (2024, 2026))


def graph_for(reader):
    llm = FakeLLM([{"intent": "company_list"}])
    nodes = {
        "classify": classify_node(llm),
        "coverage": coverage_node(reader, "Fonte: CVM (dados de 01/12/2026)"),
    }
    return build_graph(nodes=nodes), llm


def test_format_lists_every_company_with_the_count():
    text = format_coverage(COVERED)
    assert "(2)" in text
    assert "- AMBEV S.A.\n- VALE S.A." in text


def test_format_of_an_empty_base_says_so_instead_of_an_empty_list():
    assert format_coverage(Coverage([])) == "Ainda não há empresas carregadas na base."


def test_company_list_goes_to_coverage():
    assert after_classify({"intent": "company_list"}) == "coverage"


def test_company_list_question_visits_only_coverage():
    graph, llm = graph_for(lambda: COVERED)
    path = [
        next(iter(update))
        for update in graph.stream(
            {"question": "Quais empresas?"}, stream_mode="updates"
        )
    ]
    assert path == ["start_turn", "classify", "coverage"]
    assert llm.calls == 1  # only the classifier: the list is never model-written


def test_the_answer_has_the_names_and_the_attribution():
    graph, _ = graph_for(lambda: COVERED)
    out = graph.invoke({"question": "Quais empresas?"})
    assert out["status"] == "answered"
    assert "- VALE S.A." in out["answer"]
    assert out["answer"].endswith("Fonte: CVM (dados de 01/12/2026)")


def test_the_query_lists_only_the_universe_in_name_order():
    assert "JOIN universe_company" in COMPANIES_LIST_QUERY
    assert "ORDER BY c.legal_name" in COMPANIES_LIST_QUERY


def test_the_answer_states_both_year_ranges():
    text = format_coverage(COVERED)
    assert "exercícios de 2024 a 2025" in text
    assert "entregues de 2024 a 2026" in text


def test_one_year_is_not_written_as_a_range_and_a_missing_one_is_left_out():
    text = format_coverage(Coverage(NAMES, (2025, 2025), None))
    assert "exercícios de 2025." in text
    assert "Documentos" not in text


def test_the_database_reader_returns_names_and_ordered_years():
    try:
        with psycopg.connect(settings.database_url) as conn:
            loaded = conn.execute("SELECT count(*) FROM universe_company").fetchone()[0]
    except psycopg.Error:
        pytest.skip("database is not up or not migrated")
    if not loaded:
        pytest.skip("no data loaded")
    covered = db_coverage_reader(settings.database_url)()
    assert len(covered.names) == loaded
    assert covered.statement_years[0] <= covered.statement_years[1]
