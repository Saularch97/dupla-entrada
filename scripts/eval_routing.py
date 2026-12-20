"""E10 routing eval with the real LLM (card F3-02).

    uv run python scripts/eval_routing.py            # dev: both prompts, confusion matrices
    uv run python scripts/eval_routing.py --test v2  # test: ONCE, with the prompt chosen on dev

Writes `reports/e10_dev.md` / `reports/e10_test.md`. The test run refuses if the frozen file
changed or its report exists. Source: CVM ("Fonte: CVM").
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from dupla_entrada.config import settings
from dupla_entrada.evals.routing import accuracy, matrix_table
from dupla_entrada.graph.classify import PROMPTS, classify_node
from dupla_entrada.rag.generate import make_llm

GOLDEN = Path("golden")


def read(name: str) -> list[dict]:
    return [json.loads(x) for x in (GOLDEN / name).read_text("utf-8").splitlines() if x]


def run(llm, rows: list[dict], prompt: str) -> list[dict]:
    node = classify_node(llm, prompt)
    out = []
    for r in rows:
        got = node({"question": r["question"]})
        out.append({**r, "predicted": got["intent"], "got_reason": got["refusal_reason"],
                    "got_companies": got["company_texts"], "got_years": got["fiscal_years"]})  # fmt: skip
    return out


def section(prompt: str, results: list[dict]) -> list[str]:
    pairs = [(r["intent"], r["predicted"]) for r in results]
    wrong = [r for r in results if r["intent"] != r["predicted"]]
    refused = [r for r in results if r["intent"] == "out_of_scope"]
    reason_ok = sum(r["got_reason"] == r["refusal_reason"] for r in refused)
    years_ok = sum(
        sorted(r["got_years"]) == sorted(r["fiscal_years"])
        for r in results
        if r["intent"] != "out_of_scope"
    )
    n_in = sum(r["intent"] != "out_of_scope" for r in results)
    lines = [
        f"## Prompt {prompt}",
        "",
        f"routing accuracy **{accuracy(pairs):.1%}** ({len(results) - len(wrong)}/{len(results)})",
        "",
        matrix_table(pairs),
        "",
    ]
    lines.append(
        f"refusal reason correct: {reason_ok}/{len(refused)}; fiscal years extracted exactly: {years_ok}/{n_in}"
    )
    if wrong:
        lines += ["", "Wrong:", ""] + [
            f"- {r['id']} expected {r['intent']}, got {r['predicted']}: {r['question']}"
            for r in wrong
        ]
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", metavar="PROMPT")
    args = parser.parse_args()
    key = lambda k: k.get_secret_value() if k else None
    llm = make_llm(
        settings.generation_provider,
        settings.generation_model,
        key(settings.anthropic_api_key),
        key(settings.openai_api_key),
    )
    if args.test:
        report = Path("reports/e10_test.md")
        expected = (GOLDEN / "e10_test.sha256").read_text().split()[0]
        if (
            hashlib.sha256((GOLDEN / "e10_test.jsonl").read_bytes()).hexdigest()
            != expected
        ):
            sys.exit("e10_test changed since it was frozen")
        if report.exists():
            sys.exit("test was already reported once; never tune while looking at it")
        lines = [f"# E10 test (once), model `{llm.model}`", ""] + section(
            args.test, run(llm, read("e10_test.jsonl"), args.test)
        )
        report.write_text("\n".join(lines) + "\n", "utf-8")
    else:
        lines = [f"# E10 dev, model `{llm.model}`", ""]
        for prompt in PROMPTS:
            lines += section(prompt, run(llm, read("e10_dev.jsonl"), prompt)) + [""]
        Path("reports/e10_dev.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
