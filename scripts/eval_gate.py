"""LLM alone vs LLM + Jev gate on the hard dev set (needs the real providers).

    uv run python scripts/eval_gate.py --baseline   # LLM only, writes reports/gate_baseline_dev.md
    uv run python scripts/eval_gate.py              # also Jev and the real parallel gate,
                                                    # writes reports/gate_dev.md

Accuracy per threshold is computed from one recorded LLM and Jev answer per question. Latency of
the gate is measured by running the real parallel code at the chosen threshold. Dev only: the
frozen E10 test set is not read. Source: CVM ("Fonte: CVM").
"""

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from dupla_entrada.config import settings
from dupla_entrada.evals.routing import (
    accuracy,
    brier,
    false_refusals,
    percentile,
    refusal_recall,
)
from dupla_entrada.graph.classify import classify_node, user_text
from dupla_entrada.graph.gate import make_gate, should_refuse
from dupla_entrada.rag.generate import make_llm

THRESHOLDS = (0.5, 0.7, 0.8, 0.9, 0.95, 0.99)


def state_of(row: dict) -> dict:
    return {
        "question": row["question"],
        "last_entities": [{"name": n} for n in row.get("previous_companies", [])],
        "last_fiscal_years": row.get("previous_years", []),
    }


def timed(fn, *args):
    start = time.perf_counter()
    out = fn(*args)
    return out, time.perf_counter() - start


def pairs(rows, predicted):
    return [(r["intent"], p) for r, p in zip(rows, predicted, strict=True)]


def row_line(name, rows, predicted, seconds):
    ps = pairs(rows, predicted)
    return (
        f"| {name} | {accuracy(ps):.1%} | {false_refusals(ps)} | {refusal_recall(ps):.1%} "
        f"| {percentile(seconds, 0.5):.2f} s | {percentile(seconds, 0.95):.2f} s |"
    )


HEADER = [
    "| option | accuracy | false refusals | refusal recall | p50 | p95 |",
    "|---|---|---|---|---|---|",
]


def by_category(rows, columns: dict[str, list[str]]) -> list[str]:
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        groups[r["category"]].append(i)
    out = [
        "| category | n | " + " | ".join(columns) + " |",
        "|---|---|" + "---|" * len(columns),
    ]
    for category, idx in groups.items():
        cells = [f"{sum(rows[i]['intent'] == p[i] for i in idx)}/{len(idx)}" for p in columns.values()]  # fmt: skip
        out.append(f"| {category} | {len(idx)} | " + " | ".join(cells) + " |")
    return out


def wrong(rows, predicted) -> list[str]:
    return [
        f"- {r['id']} ({r['category']}) expected {r['intent']}, got {p}: {r['question']}"
        for r, p in zip(rows, predicted, strict=True)
        if r["intent"] != p
    ] or ["- none"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    key = lambda k: k.get_secret_value() if k else None
    llm = make_llm(
        settings.generation_provider,
        settings.generation_model,
        key(settings.anthropic_api_key),
        key(settings.openai_api_key),
    )
    gate = None
    if not args.baseline:
        gate = make_gate(
            key(settings.typesafe_api_key), key(settings.ai_gateway_api_key)
        )
        if gate is None:
            raise SystemExit(
                "set TYPESAFE_API_KEY or AI_GATEWAY_API_KEY, or use --baseline"
            )
    rows = [json.loads(x) for x in Path("golden/e10_hard_dev.jsonl").read_text("utf-8").splitlines()]  # fmt: skip

    node = classify_node(llm)
    llm_out, llm_seconds = zip(*(timed(node, state_of(r)) for r in rows), strict=True)
    llm_intents = [o["intent"] for o in llm_out]
    lines = [
        f"# Classify on the hard dev set ({len(rows)} questions), LLM `{llm.model}`",
        "",
    ]
    table = [*HEADER, row_line("LLM only", rows, llm_intents, llm_seconds)]
    columns = {"LLM only": llm_intents}

    if gate:
        threshold = settings.jev_threshold
        # the same text the node sends, so follow-ups carry their context
        decisions, jev_seconds = zip(*(timed(gate, user_text(state_of(r))) for r in rows), strict=True)  # fmt: skip
        jev_intents = [d.intent for d in decisions]
        table.append(row_line("Jev only (intent)", rows, jev_intents, jev_seconds))
        columns["Jev only"] = jev_intents
        for t in THRESHOLDS:
            gated = [
                "out_of_scope" if should_refuse(d, t) else i
                for d, i in zip(decisions, llm_intents, strict=True)
            ]
            ps = pairs(rows, gated)
            table.append(f"| gate at {t} (computed) | {accuracy(ps):.1%} | {false_refusals(ps)} | {refusal_recall(ps):.1%} | - | - |")  # fmt: skip
        live = classify_node(llm, gate=gate, threshold=threshold)
        live_out, live_seconds = zip(
            *(timed(live, state_of(r)) for r in rows), strict=True
        )
        live_intents = [o["intent"] for o in live_out]
        table.append(row_line(f"**gate at {threshold} (live, parallel)**", rows, live_intents, live_seconds))  # fmt: skip
        columns["gate (live)"] = live_intents
        scored = [(d.p_out_of_scope, r["intent"] == "out_of_scope") for d, r in zip(decisions, rows, strict=True)]  # fmt: skip
        refused = [i for i, r in enumerate(rows) if r["intent"] == "out_of_scope"]
        table += [
            "",
            f"Brier score of Jev's P(out_of_scope): {brier(scored):.4f}",
            f"Refusal reason correct on out-of-scope questions: LLM {sum(llm_out[i]['refusal_reason'] == rows[i]['refusal_reason'] for i in refused)}/{len(refused)}, "
            + f"Jev {sum(decisions[i].refusal_reason == rows[i]['refusal_reason'] for i in refused)}/{len(refused)}",
            f"Refused by Jev at {threshold} before the LLM was needed: {sum(should_refuse(decisions[i], threshold) for i in refused)}/{len(refused)}",
            (
                f"Median latency on out-of-scope questions: LLM {percentile([llm_seconds[i] for i in refused], 0.5):.2f} s, "
                f"gate {percentile([live_seconds[i] for i in refused], 0.5):.2f} s"
            ),
        ]

    lines += (
        table + ["", "## Correct intent by category", ""] + by_category(rows, columns)
    )
    for name, predicted in columns.items():
        lines += ["", f"## Wrong: {name}", ""] + wrong(rows, predicted)
    report = Path(
        "reports/gate_baseline_dev.md" if args.baseline else "reports/gate_dev.md"
    )
    report.write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
