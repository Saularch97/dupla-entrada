"""Numeric branch (card F3-04): plan validation, Send fan-out, partial failure, sanity, E3 cases."""

from decimal import Decimal

import pytest
from data_guard import needs_data

from dupla_entrada.evals.comparison import Case, build_cases, close, score
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.numeric import (
    Plan,
    PlanSpec,
    applicable,
    expand,
    get_metric_node,
    plan_node,
    sanity_node,
    sanity_warnings,
    validate_plan,
)


def item(code=1, metric="net_income", year=2024, **kw):
    return {"cvm_code": code, "metric": metric, "fiscal_year": year, **kw}


def test_applicability_follows_the_plan_type_rules():
    assert applicable("net_margin", "non_financial") and not applicable(
        "net_margin", "bank"
    )
    assert applicable("roe", "bank") and not applicable("gross_profit", "bank")
    assert not applicable("banana", "bank")


def test_validation_rejects_with_reason_and_rn10_suggestion():
    items = [
        item(1, "net_margin"),
        item(2, "net_margin"),
        item(3, "banana"),
        item(9, "equity"),
        item(1, "equity", 1990),
    ]
    valid, rejected = validate_plan(
        items, {1, 2, 3}, {1: "bank", 2: "non_financial", 3: "non_financial"}, 2026
    )
    assert [i["cvm_code"] for i in valid] == [2]
    reasons = {
        r["item"]["cvm_code"]: r for r in rejected if r["item"]["fiscal_year"] == 2024
    }
    assert reasons[1]["suggestion"] == "roe" and "bank" in reasons[1]["reason"]
    assert (
        "desconhecida" in reasons[3]["reason"]
        and "não foi identificada" in reasons[9]["reason"]
    )
    assert any("fora do intervalo" in r["reason"] for r in rejected)


def test_validation_drops_duplicates_and_checks_yoy_base_metric():
    valid, rejected = validate_plan(
        [item(), item(), item(1, "yoy_growth", base_metric="revenue"), item(1, "yoy_growth", base_metric="")],
        {1}, {1: "non_financial"}, 2026,
    )  # fmt: skip
    assert len(valid) == 2 and len(rejected) == 1


def test_expand_makes_the_cross_product_and_defaults_the_year():
    plan = Plan(
        items=[
            PlanSpec(
                cvm_code=1, metrics=["net_margin", "roe"], fiscal_years=[2022, 2023]
            ),
            PlanSpec(cvm_code=2, metrics=["equity"]),
        ]
    )
    items = expand(plan, {2: 2025})
    assert len(items) == 5 and items[-1] == {
        "cvm_code": 2,
        "metric": "equity",
        "fiscal_year": 2025,
    }


def tool_ok(code, metric, year, base):
    return {
        "results": [
            {
                "metric": metric,
                "value": "10",
                "unit": "BRL",
                "company_name": f"C{code}",
                "fiscal_year_end": f"{year}-12-31",
                "cvm_code": code,
            }
        ]
    }


def numeric_graph(plan: Plan, run_tool, plan_types=None):
    codes = {s.cvm_code for s in plan.items}
    return build_graph(
        nodes={
            "classify": lambda s: {"intent": "numeric"},
            "resolve_company": lambda s: {
                "entities": [{"cvm_code": c, "name": f"C{c}"} for c in codes]
            },
            "plan_metrics": plan_node(
                FakeLLM([plan]),
                lambda cs: plan_types or {c: "non_financial" for c in cs},
                lambda c: 2024,
            ),
            "get_metric": get_metric_node(run_tool),
            "sanity_check": sanity_node,
        }
    )


def test_compare_three_companies_over_four_years_fans_out_twelve_tasks():
    plan = Plan(
        items=[
            PlanSpec(
                cvm_code=c,
                metrics=["net_margin"],
                fiscal_years=[2022, 2023, 2024, 2025],
            )
            for c in (1, 2, 3)
        ]
    )
    calls = []
    out = numeric_graph(plan, lambda *a: calls.append(a) or tool_ok(*a)).invoke(
        {"question": "Compare a margem líquida de X, Y e Z de 2022 a 2025"}
    )
    assert (
        len(out["plan"]) == 12
        and len(calls) == 12
        and len(out["numeric_results"]) == 12
    )
    assert {o["request"]["fiscal_year"] for o in out["numeric_results"]} == {
        2022,
        2023,
        2024,
        2025,
    }


def test_one_failing_item_does_not_bring_down_the_others():
    def flaky(code, metric, year, base):
        if code == 2:
            return {"error": "no fiscal year ending in 2024", "type": "PeriodNotFound"}
        if code == 3:
            raise RuntimeError("database hiccup")
        return tool_ok(code, metric, year, base)

    plan = Plan(
        items=[
            PlanSpec(cvm_code=c, metrics=["equity"], fiscal_years=[2024])
            for c in (1, 2, 3)
        ]
    )
    out = numeric_graph(plan, flaky).invoke({"question": "q"})
    by_code = {o["request"]["cvm_code"]: o for o in out["numeric_results"]}
    assert by_code[1]["result"] and by_code[1]["error"] is None
    assert by_code[2]["error"]["type"] == "PeriodNotFound"
    assert by_code[3]["error"]["type"] == "RuntimeError"


def test_invalid_plan_items_are_never_executed_and_an_empty_plan_still_reaches_the_end():
    calls = []
    plan = Plan(
        items=[PlanSpec(cvm_code=1, metrics=["net_margin"], fiscal_years=[2024])]
    )
    out = numeric_graph(
        plan, lambda *a: calls.append(a) or tool_ok(*a), {1: "bank"}
    ).invoke({"question": "q"})
    assert calls == [] and out["plan_rejected"][0]["suggestion"] == "roe"
    assert (
        out["numeric_results"][0]["error"]["type"] == "EmptyPlan"
        and out["status"] == "answered"
    )


def test_sanity_flags_sign_and_magnitude_but_never_edits():
    def res(metric, value, unit="BRL"):
        return {
            "result": {
                "metric": metric,
                "value": value,
                "unit": unit,
                "company_name": "X",
                "fiscal_year_end": "2024-12-31",
            },
            "error": None,
        }

    flagged = sanity_warnings(
        [
            res("revenue", "-5"),
            res("total_assets", "9e15"),
            res("roe", "55", "ratio"),
            res("net_income", "-1"),
            res("equity", "100"),
        ]
    )
    assert len(flagged) == 3 and not any("net_income" in w for w in flagged)


def test_e3_cases_group_three_companies_and_score_values():
    rows = [
        {
            "cvm_code": c,
            "metric": "equity",
            "ref_date": "2024-12-31",
            "scope": "consolidated",
            "expected_value": str(c * 10),
        }
        for c in range(1, 7)
    ]
    cases = build_cases(rows, 3)
    assert len(cases) == 2 and cases[0].expected == {
        1: Decimal(10),
        2: Decimal(20),
        3: Decimal(30),
    }
    assert score(cases[0], {1: Decimal(10), 2: Decimal(20), 3: Decimal(30)})
    assert not score(cases[0], {1: Decimal(10), 2: Decimal(20)})
    assert close(
        Decimal("0.0258569999"), Decimal("0.0258569999000000001")
    ) and not close(Decimal(1), Decimal(2))
    assert isinstance(cases[0], Case)


@needs_data
def test_real_database_comparison_matches_the_golden_values():
    import psycopg
    import pytest

    from dupla_entrada.config import settings
    from dupla_entrada.graph.numeric import db_tools

    try:
        run_tool, _, latest_year = db_tools(settings.database_url)
        out = run_tool(9512, "net_income", 2025, None)
    except psycopg.OperationalError:
        pytest.skip("database is not up")
    assert Decimal(out["results"][0]["value"]) == Decimal(110605000000)
    assert latest_year(9512) == 2025


@pytest.mark.parametrize(
    ("question", "years", "expected"),
    [
        (
            "Qual o crescimento de patrimonio do Itau de 2024 para 2025?",
            [2024, 2025],
            [2025],
        ),
        ("Quanto cresceu o patrimônio entre 2024 e 2025?", [2024, 2025], [2025]),
        ("Qual o crescimento de 2024 a 2025?", [2024, 2025], [2025]),
        ("Qual o crescimento de 2024 até 2025?", [2024, 2025], [2025]),
        (
            "Qual o crescimento do patrimônio em 2024 e em 2025?",
            [2024, 2025],
            [2024, 2025],
        ),
        ("Qual o crescimento de 2024 e 2025?", [2024, 2025], [2024, 2025]),
        (
            "Qual o crescimento de 2023 para 2024 e de 2024 para 2025?",
            [2023, 2024, 2025],
            [2024, 2025],
        ),
        ("Qual o crescimento de 2022 para 2025?", [2022, 2025], [2022, 2025]),
        ("Qual o crescimento de 2024 para 2025?", [2025], [2025]),
        ("Quanto o patrimônio cresceu?", [], [2024]),
    ],
)
def test_a_growth_from_one_year_to_the_next_is_computed_only_once(
    question, years, expected
):
    plan = Plan(
        items=[
            PlanSpec(
                cvm_code=19348,
                metrics=["yoy_growth", "equity"],
                fiscal_years=years,
                base_metric="equity",
            )
        ]
    )
    items = expand(plan, {19348: 2024}, question)
    assert [i["fiscal_year"] for i in items if i["metric"] == "yoy_growth"] == expected
    # the other metrics keep every year named
    others = [i["fiscal_year"] for i in items if i["metric"] == "equity"]
    assert others == (years or [2024])


def test_a_span_for_one_company_does_not_drop_the_year_asked_for_another():
    plan = Plan(
        items=[
            PlanSpec(cvm_code=1, metrics=["yoy_growth"], fiscal_years=[2024, 2025], base_metric="equity"),
            PlanSpec(cvm_code=2, metrics=["yoy_growth"], fiscal_years=[2024], base_metric="equity"),
        ]
    )  # fmt: skip
    items = expand(plan, {}, "De 2024 para 2025 no primeiro, e em 2024 no segundo?")
    assert [(i["cvm_code"], i["fiscal_year"]) for i in items] == [(1, 2025), (2, 2024)]


def test_plan_metrics_gives_the_question_to_expand():
    plan = Plan(
        items=[
            PlanSpec(cvm_code=19348, metrics=["yoy_growth"], fiscal_years=[2024, 2025], base_metric="equity")
        ]
    )  # fmt: skip
    node = plan_node(
        FakeLLM([plan]),
        lambda codes: {c: "bank" for c in codes},
        lambda code: 2025,
    )
    out = node(
        {
            "question": "Crescimento do patrimônio de 2024 para 2025?",
            "entities": [{"cvm_code": 19348, "name": "Itaú"}],
        }
    )
    assert [i["fiscal_year"] for i in out["plan"]] == [2025]
