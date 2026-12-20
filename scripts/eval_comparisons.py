"""E3: multi-company comparisons through the real numeric branch of the graph (card F3-04).

    uv run python scripts/eval_comparisons.py            # dev
    uv run python scripts/eval_comparisons.py --test     # test, once

The planner LLM is a scripted `FakeLLM` that returns the plan for the case (the card asks for the
scripted fake): this measures the Send fan-out, the tool calls, the reducer and the values, not the
planner's language understanding (E10 and the live runs cover that). Source: CVM ("Fonte: CVM").
"""

import argparse
import hashlib
import sys
from decimal import Decimal
from pathlib import Path

from dupla_entrada.config import settings
from dupla_entrada.evals.comparison import build_cases, read_golden, score
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.numeric import (
    Plan,
    PlanSpec,
    db_tools,
    get_metric_node,
    plan_node,
    sanity_node,
)

LIMIT = 8  # cases per metric: ~60 cases, each one a 3-company fan-out


def run_case(case, tools) -> dict[int, Decimal]:
    run_tool, plan_types, latest_year = tools
    plan = Plan(
        items=[
            PlanSpec(
                cvm_code=c,
                metrics=[case.metric],
                fiscal_years=[case.fiscal_year],
                base_metric=case.base_metric,
            )
            for c in case.expected
        ]
    )
    llm = FakeLLM([plan])
    graph = build_graph(
        nodes={
            "classify": lambda s: {"intent": "numeric"},
            "resolve_company": lambda s: {
                "entities": [{"cvm_code": c, "name": str(c)} for c in case.expected]
            },
            "plan_metrics": plan_node(llm, plan_types, latest_year),
            "get_metric": get_metric_node(run_tool),
            "sanity_check": sanity_node,
        }
    )
    out = graph.invoke({"question": "comparação"})
    return {
        o["result"]["cvm_code"]: Decimal(o["result"]["value"])
        for o in out["numeric_results"]
        if o["result"]
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    split = "test" if parser.parse_args().test else "dev"
    if split == "test":
        for name in ("golden_numeric_test", "golden_derived_test"):
            expected = Path(f"golden/{name}.sha256").read_text().split()[0]
            if (
                hashlib.sha256(Path(f"golden/{name}.jsonl").read_bytes()).hexdigest()
                != expected
            ):
                sys.exit(f"{name} changed since it was frozen")
        if Path("reports/e3_test.md").exists():
            sys.exit("test was already reported once")
    rows = read_golden(
        f"golden/golden_numeric_{split}.jsonl", f"golden/golden_derived_{split}.jsonl"
    )
    cases = build_cases(rows, 3, LIMIT)
    tools = db_tools(settings.database_url)
    failures, per_metric = [], {}
    for case in cases:
        ok = score(case, run_case(case, tools))
        per_metric.setdefault(case.metric, []).append(ok)
        if not ok:
            failures.append(case)
    total = sum(len(v) for v in per_metric.values())
    passed = sum(sum(v) for v in per_metric.values())
    lines = [
        f"# E3 {split}: 3-company comparisons through the graph",
        "",
        f"**{passed}/{total}** cases ({passed / total:.1%}), target 100%",
        "",
        "| metric | cases | correct |",
        "|---|---|---|",
    ]
    lines += [f"| {m} | {len(v)} | {sum(v)} |" for m, v in sorted(per_metric.items())]
    lines += [
        "",
        *[f"- FAIL {c.metric} {c.fiscal_year} {sorted(c.expected)}" for c in failures],
    ]
    Path(f"reports/e3_{split}.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
