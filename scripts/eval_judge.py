"""Calibrate the faithfulness judge against labelled cases, and compare with Ragas (card F3-13).

    uv run python scripts/eval_judge.py

31 cases in `golden/judge_cases.jsonl`: 30 built as 15 faithful and 15 unfaithful, labelled by Claude, plus
real answers the judge got wrong, labelled by Saulo (`j31`). For the first 30: `reports/judge_sheet_for_saulo.csv` is the same set without labels for
Saulo to label independently; compare it with `faithful` in the jsonl to get a human-vs-label kappa.
Writes `reports/judge_calibration.md`.
"""

import asyncio
import csv
import json
import warnings
from pathlib import Path

import openai

from dupla_entrada.config import settings
from dupla_entrada.evals.judge import (
    RUBRIC,
    FaithfulnessVerdict,
    accuracy,
    cohen_kappa,
    user_prompt,
)
from dupla_entrada.rag.generate import OpenAILLM

JUDGE_MODEL = "gpt-4.1"
RAGAS_THRESHOLD = (
    0.99  # a response is "faithful" for Ragas only if (almost) every claim is supported
)


def ragas_scores(cases: list[dict], api_key: str) -> list[float] | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from ragas.llms import llm_factory
            from ragas.metrics.collections import Faithfulness

            client = openai.AsyncOpenAI(api_key=api_key)
            metric = Faithfulness(llm=llm_factory(JUDGE_MODEL, client=client))

            async def run_all() -> list[float]:
                out = []
                for c in cases:
                    result = await metric.ascore(
                        user_input=c["question"],
                        response=c["answer"],
                        retrieved_contexts=c["contexts"],
                    )
                    out.append(float(result.value))
                return out

            return asyncio.run(run_all())
    except Exception as error:  # noqa: BLE001  report, do not hide: the table says "not run"
        print("ragas failed:", type(error).__name__, str(error)[:300])
        return None


def main() -> None:
    key = settings.openai_api_key.get_secret_value()
    cases = [
        json.loads(line)
        for line in Path("golden/judge_cases.jsonl").read_text("utf-8").splitlines()
    ]
    judge = OpenAILLM(JUDGE_MODEL, key)
    verdicts = [
        judge.parse(
            RUBRIC,
            user_prompt(c["question"], c["contexts"], c["answer"]),
            FaithfulnessVerdict,
        )
        for c in cases
    ]
    labels = [c["faithful"] for c in cases]
    got = [v.faithful for v in verdicts]
    acc, kappa = accuracy(labels, got), cohen_kappa(labels, got)

    scores = ragas_scores(cases, key)
    lines = [
        "# Faithfulness judge calibration",
        "",
        (
            f"Judge: `{JUDGE_MODEL}` with a rubric (generator is `{settings.generation_model}`: same vendor, different model). "
            "Labels: written by Claude by construction (not a human); sheet for Saulo in `judge_sheet_for_saulo.csv`."
        ),
        "",
        "| rater vs labels | accuracy | Cohen's kappa |",
        "|---|---|---|",
        f"| rubric judge | {acc:.0%} | {kappa:.2f} |",
    ]
    if scores is not None:
        ragas_got = [s >= RAGAS_THRESHOLD for s in scores]
        lines.append(
            f"| Ragas Faithfulness (score >= {RAGAS_THRESHOLD}) | {accuracy(labels, ragas_got):.0%} | {cohen_kappa(labels, ragas_got):.2f} |"
        )
        lines.append(
            f"| rubric judge vs Ragas | {accuracy(got, ragas_got):.0%} | {cohen_kappa(got, ragas_got):.2f} |"
        )
        mean_faithful = sum(
            s for s, c in zip(scores, cases, strict=True) if c["faithful"]
        ) / sum(labels)
        mean_unfaithful = sum(
            s for s, c in zip(scores, cases, strict=True) if not c["faithful"]
        ) / (len(labels) - sum(labels))
        lines += [
            "",
            f"Ragas mean score: faithful cases {mean_faithful:.2f}, unfaithful cases {mean_unfaithful:.2f}.",
        ]
    else:
        lines += [
            "",
            "Ragas: **not run** (it failed, see the console output of this script).",
        ]
    lines += ["", "## Disagreements with the labels (judge)", ""]
    for c, v, s in zip(cases, verdicts, scores or [None] * len(cases), strict=True):
        if v.faithful != c["faithful"]:
            lines += [
                f"- {c['id']} ({c['kind']}): label {c['faithful']}, judge {v.faithful}; unsupported: {v.unsupported}"
            ]
    by_kind: dict[str, list[bool]] = {}
    for c, v in zip(cases, verdicts, strict=True):
        by_kind.setdefault(c["kind"], []).append(v.faithful == c["faithful"])
    lines += ["", "## Accuracy by kind of error", ""] + [
        f"- {k}: {sum(v)}/{len(v)}" for k, v in sorted(by_kind.items())
    ]
    Path("reports/judge_calibration.md").write_text("\n".join(lines) + "\n", "utf-8")
    with open(
        "reports/judge_sheet_for_saulo.csv", "w", newline="", encoding="utf-8"
    ) as f:
        writer = csv.writer(f)
        writer.writerow(
            ["id", "question", "contexts", "answer", "faithful (true/false)"]
        )
        for c in cases:
            writer.writerow(
                [c["id"], c["question"], " || ".join(c["contexts"]), c["answer"], ""]
            )
    print("\n".join(lines[:14]))


if __name__ == "__main__":
    main()
