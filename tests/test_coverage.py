"""The `coverage` node: the list of companies the app can answer about. Offline."""

from dupla_entrada.graph.build import after_classify, build_graph
from dupla_entrada.graph.classify import classify_node
from dupla_entrada.graph.coverage import (
    COMPANIES_LIST_QUERY,
    coverage_node,
    format_company_list,
)
from dupla_entrada.graph.fake_llm import FakeLLM

NAMES = ["AMBEV S.A.", "VALE S.A."]


def graph_for(reader):
    llm = FakeLLM([{"intent": "company_list"}])
    nodes = {
        "classify": classify_node(llm),
        "coverage": coverage_node(reader, "Fonte: CVM (dados de 01/12/2026)"),
    }
    return build_graph(nodes=nodes), llm


def test_format_lists_every_company_with_the_count():
    text = format_company_list(NAMES)
    assert "(2)" in text
    assert "- AMBEV S.A.\n- VALE S.A." in text


def test_format_of_an_empty_base_says_so_instead_of_an_empty_list():
    assert format_company_list([]) == "Ainda não há empresas carregadas na base."


def test_company_list_goes_to_coverage():
    assert after_classify({"intent": "company_list"}) == "coverage"


def test_company_list_question_visits_only_coverage():
    graph, llm = graph_for(lambda: NAMES)
    path = [
        next(iter(update))
        for update in graph.stream(
            {"question": "Quais empresas?"}, stream_mode="updates"
        )
    ]
    assert path == ["start_turn", "classify", "coverage"]
    assert llm.calls == 1  # only the classifier: the list is never model-written


def test_the_answer_has_the_names_and_the_attribution():
    graph, _ = graph_for(lambda: NAMES)
    out = graph.invoke({"question": "Quais empresas?"})
    assert out["status"] == "answered"
    assert "- VALE S.A." in out["answer"]
    assert out["answer"].endswith("Fonte: CVM (dados de 01/12/2026)")


def test_the_query_lists_only_the_universe_in_name_order():
    assert "JOIN universe_company" in COMPANIES_LIST_QUERY
    assert "ORDER BY c.legal_name" in COMPANIES_LIST_QUERY
