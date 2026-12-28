"""synthesize + verify + respond with a bounded loop (card F3-06): three scenarios with the FakeLLM."""

from datetime import date
from decimal import Decimal

import pytest
from langgraph.errors import GraphRecursionError

from dupla_entrada.graph.answer import (
    NO_SOURCES,
    SAFE,
    SYSTEM,
    build_user_prompt,
    deterministic_failure,
    drop_stray_markers,
    refuse_node,
    respond_node,
    safe_message,
    synthesize_node,
    validate_answer,
    verify_node,
)
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.rag.generate import INCONCLUSIVE, Answer
from dupla_entrada.tools.schemas import MetricName, NumericResult, Provenance, Scope
from dupla_entrada.verify.answer import quoted_in, verify_answer


def result(value="110605000000", metric="net_income", unit="BRL") -> dict:
    prov = Provenance(doc_id=7, version=1, ref_date=date(2025, 12, 31), fiscal_year_end=date(2025, 12, 31), scope=Scope.CONSOLIDATED, statement="DRE", account_code="3.11", account_name="Lucro", source_file="x.csv")  # fmt: skip
    return NumericResult(metric=MetricName(metric), value=Decimal(value), unit=unit, cvm_code=9512, company_name="PETROBRAS", plan_type="non_financial", rule_version=1, scope=Scope.CONSOLIDATED, fiscal_year_end=date(2025, 12, 31), doc_id=7, version=1, provenance=[prov]).model_dump(mode="json")  # fmt: skip


def run(llm, evidence=None, intent="numeric", numeric=True, **extra):
    nodes = {
        "classify": lambda s: {"intent": intent},
        "resolve_company": lambda s: {"entities": [{"cvm_code": 9512, "name": "P"}]},
        "plan_metrics": lambda s: {
            "plan": [{"cvm_code": 9512, "metric": "net_income", "fiscal_year": 2025}]
        },
        "get_metric": lambda payload: {
            "numeric_results": [
                {
                    "request": payload["request"],
                    "result": result() if numeric else None,
                    "error": None
                    if numeric
                    else {"error": "sem dados", "type": "PeriodNotFound"},
                }
            ]
        },
        "textual_branch": lambda s: {
            "evidence": evidence or [],
            "evidence_ok": bool(evidence),
        },
        "synthesize": synthesize_node(llm),
        "verify": verify_node,
        "respond": respond_node(),
        "refuse": refuse_node(),
    }
    return build_graph(nodes=nodes).invoke(
        {"question": "Qual o lucro da Petrobras em 2025?", **extra}
    )


GOOD = Answer(
    conclusive=True,
    answer="A Petrobras teve lucro líquido de R$ 110,61 bilhões no exercício encerrado em 2025-12-31, consolidado.",
    citations=[],
)
BAD = Answer(
    conclusive=True,
    answer="A Petrobras teve lucro líquido de R$ 98,00 bilhões no exercício de 2025, consolidado.",
    citations=[],
)


def test_a_gets_it_right_first_time():
    llm = FakeLLM([GOOD])
    out = run(llm)
    assert out["status"] == "answered" and out["synth_attempts"] == 1 and llm.calls == 1
    assert (
        out["answer"].endswith("Fonte: CVM")
        and out["sources"][0]["value"] == "110605000000"
    )


def test_b_gets_it_wrong_then_fixes_it_with_the_offending_number_as_feedback():
    llm = FakeLLM([BAD, GOOD])
    out = run(llm)
    assert out["status"] == "answered" and out["synth_attempts"] == 2
    assert (
        "98,00" in llm.prompts[1] and "CORREÇÃO" in llm.prompts[1]
    )  # the second call is told what was wrong
    assert "R$ 110,61 bilhões" in out["answer"]


def test_c_always_wrong_ends_in_a_safe_answer_with_no_numbers():
    llm = FakeLLM([BAD, BAD])
    out = run(llm)
    assert (
        out["status"] == "unverified" and out["synth_attempts"] == 2 and llm.unused == 0
    )
    assert SAFE in out["answer"] and "98" not in out["answer"] and out["sources"] == []
    assert out["citations"] == []


def test_no_infinite_loop_is_possible_even_with_a_stubborn_model():
    llm = FakeLLM([BAD] * 5)
    run(llm)
    assert llm.calls == 2  # the counter stops it long before the recursion limit


def test_recursion_limit_is_a_second_brake():
    llm = FakeLLM([GOOD])
    graph = build_graph(nodes={"synthesize": synthesize_node(llm)})
    with pytest.raises(GraphRecursionError):
        graph.invoke({"question": "q"}, {"recursion_limit": 3})


def test_every_item_failing_answers_without_calling_the_llm():
    llm = FakeLLM([])
    out = run(llm, numeric=False)
    assert llm.calls == 0 and "sem dados" in out["answer"]
    # RN-13: a period without data is a refusal with a reason, not a generic failure
    assert out["status"] == "refused" and out["refusal_reason"] == "no_data"


def test_textual_question_without_evidence_is_inconclusive_without_the_llm():
    llm = FakeLLM([])
    out = run(llm, intent="textual", numeric=False)
    assert llm.calls == 0 and out["answer"].startswith(INCONCLUSIVE)


def test_textual_answer_may_quote_a_number_that_a_cited_passage_states():
    ev = [
        {
            "n": 1,
            "chunk_id": "c1",
            "text": "A companhia aprovou proventos de R$ 13,45 bilhões em 20 de setembro de 2024.",
            "link": "https://x",
            "label": "FR",
        }
    ]
    ans = Answer(
        conclusive=True,
        answer="Foram aprovados R$ 13,45 bilhões em proventos [1].",
        citations=[1],
    )
    out = run(FakeLLM([ans]), evidence=ev, intent="textual", numeric=False)
    assert out["status"] == "answered" and out["citations"][0]["link"] == "https://x"


def test_a_number_that_no_passage_states_is_rejected_even_when_cited():
    ev = [
        {
            "n": 1,
            "chunk_id": "c1",
            "text": "proventos de R$ 13,45 bilhões",
            "link": "",
            "label": "FR",
        }
    ]
    ans = Answer(
        conclusive=True,
        answer="Foram aprovados R$ 99,99 bilhões em proventos [1].",
        citations=[1],
    )
    out = run(FakeLLM([ans, ans]), evidence=ev, intent="textual", numeric=False)
    assert out["status"] == "unverified"


def test_citation_to_an_evidence_that_was_not_sent_is_rejected():
    ev = [{"n": 1, "chunk_id": "c1", "text": "texto", "link": "", "label": "FR"}]
    bad = Answer(conclusive=True, answer="Algo [4].", citations=[4])
    ok = Answer(conclusive=True, answer="Algo [1].", citations=[1])
    out = run(FakeLLM([bad, ok]), evidence=ev, intent="textual", numeric=False)
    assert out["status"] == "answered" and out["synth_attempts"] == 2


def test_model_may_say_inconclusive_and_causality_rule_is_in_the_prompt():
    out = run(FakeLLM([Answer(conclusive=False, answer="", citations=[])]))
    assert out["status"] == "inconclusive" and out["answer"].startswith(INCONCLUSIVE)
    assert "CAUSOU" in SYSTEM and "DADO" in SYSTEM


def test_prompt_shows_formatted_facts_unavailable_and_rejected_items():
    state = {"question": "q", "numeric_results": [{"request": None, "result": result("0.1234", "roe", "ratio"), "error": None}, {"request": {"cvm_code": 1, "metric": "equity", "fiscal_year": 2024}, "result": None, "error": {"error": "sem dados", "type": "X", "suggestion": "roe"}}], "plan_rejected": [{"item": {"metric": "net_margin"}, "reason": "não se aplica", "suggestion": "roe"}], "evidence": []}  # fmt: skip
    prompt = build_user_prompt(state)
    assert (
        "valor: 12,34%" in prompt
        and "INDISPONÍVEIS" in prompt
        and "RECUSADOS" in prompt
        and "Sugestão: roe" in prompt
    )


def test_refusals_are_useful_and_name_what_the_system_does():
    out = refuse_node()(
        {"refusal_reason": "investment_advice", "intent": "out_of_scope"}
    )
    assert out["status"] == "refused" and "Posso mostrar" in out["answer"]
    assert "cotações" in refuse_node()({"refusal_reason": "quote"})["answer"]


def test_validation_and_quote_helpers():
    assert (
        validate_answer(Answer(conclusive=True, answer="x", citations=[1]), {1}) == ""
    )
    assert (
        validate_answer(Answer(conclusive=True, answer=" ", citations=[]), set())
        == "empty_answer"
    )
    assert deterministic_failure({"intent": "textual"}) == (
        INCONCLUSIVE,
        "inconclusive",
        None,
    )
    from dupla_entrada.verify.numbers import extract_numbers

    number = extract_numbers("R$ 13,45 bilhões").numbers[0]
    assert quoted_in(number, ["valor de R$ 13,45 bilhões"]) and not quoted_in(
        number, ["valor de R$ 3,45 bilhões"]
    )
    assert verify_answer("lucro em 2024", [], ["exercício 2024"], "").ok


def test_citation_markers_are_not_counted_as_numbers_by_the_verifier():
    ev = [
        {
            "n": 1,
            "chunk_id": "c1",
            "text": "texto sem números",
            "link": "",
            "label": "FR",
        }
    ]
    ans = Answer(
        conclusive=True, answer="A empresa anunciou a mudança [1].", citations=[1]
    )
    out = run(FakeLLM([ans]), evidence=ev, intent="textual", numeric=False)
    assert out["status"] == "answered" and out["synth_attempts"] == 1


def test_stray_citation_markers_without_evidence_are_removed_not_retried():
    llm = FakeLLM(
        [
            Answer(
                conclusive=True,
                answer="A Petrobras teve lucro líquido de R$ 110,61 bilhões [1].",
                citations=[1],
            )
        ]
    )
    out = run(llm)
    assert (
        out["status"] == "answered"
        and out["synth_attempts"] == 1
        and "[1]" not in out["answer"]
    )


def test_dates_reach_the_model_in_brazilian_format():
    from dupla_entrada.graph.answer import br_date

    assert br_date("2025-12-31") == "31/12/2025"


def test_a_metric_that_does_not_apply_to_the_plan_type_is_a_refusal_with_the_suggestion():
    from dupla_entrada.graph.answer import deterministic_failure

    state = {
        "intent": "numeric",
        "numeric_results": [],
        "plan_rejected": [
            {
                "item": {},
                "reason": "net_margin não se aplica ao tipo de plano bank",
                "suggestion": "roe",
            }
        ],
    }
    text, status, reason = deterministic_failure(state)
    assert (
        status == "refused" and reason == "unsupported_plan" and "Sugestão: roe" in text
    )


def test_mixed_errors_are_not_called_a_refusal():
    from dupla_entrada.graph.answer import deterministic_failure

    outcomes = [
        {
            "request": {"metric": "equity", "cvm_code": 1, "fiscal_year": 2024},
            "result": None,
            "error": {"type": "PeriodNotFound", "error": "x"},
        },
        {
            "request": {"metric": "equity", "cvm_code": 2, "fiscal_year": 2024},
            "result": None,
            "error": {"type": "AccountNotFound", "error": "y"},
        },
    ]
    text, status, reason = deterministic_failure(
        {"intent": "numeric", "numeric_results": outcomes}
    )
    assert status == "inconclusive" and reason is None and "Não consegui obter" in text


def test_fact_line_marks_a_restated_value_with_its_original():
    from dupla_entrada.graph.answer import fact_line

    base = {
        "company_name": "BTG", "metric": "total_assets", "label": "", "fiscal_year_end": "2025-12-31",
        "scope": "consolidated", "unit": "BRL", "value": "809300000000", "version": 2,
    }  # fmt: skip

    assert "REAPRESENTADO" not in fact_line(base)
    line = fact_line({**base, "original_value": "805970000000"})
    assert (
        "REAPRESENTADO" in line
        and "R$ 805,97 bilhões" in line
        and "R$ 809,30 bilhões" in line
    )


def test_fact_line_ignores_a_restatement_invisible_at_the_displayed_precision():
    from dupla_entrada.graph.answer import fact_line

    base = {
        "company_name": "X", "metric": "net_income", "label": "", "fiscal_year_end": "2024-12-31",
        "scope": "consolidated", "unit": "BRL", "value": "-87205000", "version": 1,
    }  # fmt: skip

    assert "REAPRESENTADO" not in fact_line({**base, "original_value": "-87206000"})


def test_system_prompt_keeps_the_role_of_dates_and_attributes_statements():
    """j31: a "data de corte" became a payment date and a press report became a company announcement."""
    assert "o papel que a evidência dá a ela" in SYSTEM
    assert "Diga quem afirmou" in SYSTEM


def reply(text, citations):
    return Answer(conclusive=True, answer=text, citations=citations)


def test_a_made_up_marker_beside_a_real_one_is_removed():
    fixed = drop_stray_markers(
        reply("Novo programa [4][6]. Outro [6] [2].", [2, 4, 6]), {1, 2, 4}
    )
    assert fixed.answer == "Novo programa [4]. Outro [2]."
    assert fixed.citations == [2, 4]


def test_a_made_up_marker_on_its_own_is_left_for_the_validation_to_reject():
    fixed = drop_stray_markers(reply("Aprovado [6]. Depois [6][7].", [6]), {1})
    assert fixed.answer == "Aprovado [6]. Depois [6][7]." and fixed.citations == [6]


def test_the_message_says_sources_failed_when_there_was_no_usable_draft():
    assert safe_message({"reason": "invalid draft"}) == NO_SOURCES
    assert safe_message({"reason": "R$ 98,00 bilhões"}) == SAFE


def test_a_zero_set_as_the_letter_o_in_the_filing_still_supports_the_number():
    from dupla_entrada.verify.answer import verify_answer

    cited = ["Alavancagem (dívida líquida/EBITDA): O,76x"]
    assert verify_answer("A alavancagem era de 0,76x.", [], cited).ok
    assert not verify_answer("A alavancagem era de 0,86x.", [], cited).ok
