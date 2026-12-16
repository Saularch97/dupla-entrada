"""Numeric eval harness (card F1-14): E1 to E4 on the golden set, plus E8 and E12 through pytest. No LLM, no tokens.

    uv run python -m dupla_entrada.evals.run_numeric            # dev split (the one you may look at)
    uv run python -m dupla_entrada.evals.run_numeric --split test   # final numbers: do not tune after seeing them

Writes reports/numeric_<commit>.json and .md. Exit code is not zero if a threshold fails
(E1 to E3 = 100%, E4 >= 95%, E8 and E12 green).

Which code each experiment exercises:
    E1  metrics.service.calculate          (basic metrics against the independent golden)
    E2  metrics.service.calculate          (net_margin, roe, yoy_growth)
    E3  tools.core.get_metric              (several companies in a row: values and ranking)
    E4  cli.answer -> entities.resolve -> tools.core -> metrics   (pt-BR questions, text asserts)
"""

import argparse
import json
import subprocess
import sys
from datetime import date
from decimal import Decimal
from itertools import combinations
from pathlib import Path

import psycopg

from dupla_entrada.cli import answer
from dupla_entrada.config import settings
from dupla_entrada.formatting import format_value
from dupla_entrada.metrics.model import AccountNotFound, MetricError
from dupla_entrada.metrics.service import calculate
from dupla_entrada.tools import core
from dupla_entrada.tools.schemas import MetricName

GOLDEN = Path("golden")
REPORTS = Path("reports")
THRESHOLDS = {"E1": 1.0, "E2": 1.0, "E3": 1.0, "E4": 0.95, "E8": 1.0, "E12": 1.0}
TOLERANCE = Decimal(
    "0.0000001"
)  # absolute, in reais or ratio: both sides are exact Decimal arithmetic


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def git_commit() -> str:
    run = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
        text=True,
        check=False,
    )
    return run.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")


def run_e1(conn: psycopg.Connection, cases: list[dict]) -> dict:
    failures = []
    for item in cases:
        ref = date.fromisoformat(item["ref_date"])
        try:
            got = calculate(conn, item["cvm_code"], item["metric"], ref)
        except AccountNotFound:
            if not item["expected_unavailable"]:
                failures.append(
                    {
                        "case": item["case_id"],
                        "why": "AccountNotFound but a value was expected",
                    }
                )
            continue
        except MetricError as error:
            failures.append(
                {"case": item["case_id"], "why": f"{type(error).__name__}: {error}"}
            )
            continue
        if item["expected_unavailable"]:
            failures.append(
                {
                    "case": item["case_id"],
                    "why": f"expected unavailable, got {got.value}",
                }
            )
        elif (
            abs(got.value - Decimal(item["expected_value"])) > TOLERANCE
            or got.scope != item["scope"]
        ):
            failures.append(
                {
                    "case": item["case_id"],
                    "why": f"expected {item['expected_value']} {item['scope']}, got {got.value} {got.scope}",
                }
            )
    return summarize(len(cases), failures)


def run_e2(conn: psycopg.Connection, cases: list[dict]) -> dict:
    failures = []
    for item in cases:
        try:
            got = calculate(
                conn,
                item["cvm_code"],
                item["metric"],
                date.fromisoformat(item["ref_date"]),
                base_metric=item["base_metric"],
            )
        except MetricError as error:
            failures.append(
                {"case": item["case_id"], "why": f"{type(error).__name__}: {error}"}
            )
            continue
        if abs(got.value - Decimal(item["expected_value"])) > TOLERANCE:
            failures.append(
                {
                    "case": item["case_id"],
                    "why": f"expected {item['expected_value']}, got {got.value}",
                }
            )
    return summarize(len(cases), failures)


def run_e3(conn: psycopg.Connection, cases: list[dict]) -> dict:
    """Comparisons through the tool layer: for pairs of companies, both values and the ranking must match the golden."""
    available = [
        c
        for c in cases
        if c["metric"] == "net_income"
        and not c["expected_unavailable"]
        and c["scope"] == "consolidated"
    ]
    pairs = list(combinations(available[:: max(1, len(available) // 14)][:14], 2))[:60]
    failures = []
    for first, second in pairs:
        values = {}
        for item in (first, second):
            response = core.get_metric(
                conn, item["cvm_code"], MetricName.NET_INCOME, int(item["ref_date"][:4])
            )
            values[item["cvm_code"]] = (
                Decimal(response["results"][0]["value"])
                if "results" in response
                else None
            )
        expected = {
            i["cvm_code"]: Decimal(i["expected_value"]) for i in (first, second)
        }
        ranking_ok = None not in values.values() and (
            max(values, key=values.get) == max(expected, key=expected.get)
        )  # type: ignore[arg-type]
        if not ranking_ok or any(
            abs(values[c] - expected[c]) > TOLERANCE
            for c in expected
            if values[c] is not None
        ):
            failures.append(
                {
                    "case": f"{first['cvm_code']} x {second['cvm_code']}",
                    "why": f"{values} vs {expected}",
                }
            )
    return summarize(len(pairs), failures)


def run_e4(conn: psycopg.Connection, cases: list[dict]) -> dict:
    failures = []
    for item in cases:
        text = answer(conn, item["question"])
        expects = list(item["expect"])
        if item.get("expected_value"):
            expects.append(format_value(Decimal(item["expected_value"]), "BRL"))
        missing = [e for e in expects if e not in text]
        present = [a for a in item["absent"] if a in text]
        if missing or present:
            failures.append(
                {
                    "case": item["id"],
                    "kind": item["kind"],
                    "question": item["question"],
                    "missing": missing,
                    "unexpected": present,
                    "got": text[:200],
                }
            )
    by_kind: dict[str, list[int]] = {}
    for item in cases:
        by_kind.setdefault(item["kind"], [0, 0])[1] += 1
    for failure in failures:
        by_kind[failure["kind"]][0] += 1
    result = summarize(len(cases), failures)
    result["failures_by_kind"] = {
        k: f"{v[0]}/{v[1]}" for k, v in by_kind.items() if v[0]
    }
    return result


def run_pytest(label: str, target: str) -> dict:
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", target],
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "total": 1,
        "passed": int(run.returncode == 0),
        "rate": float(run.returncode == 0),
        "detail": run.stdout.strip().splitlines()[-1]
        if run.stdout
        else run.stderr[-200:],
    }


def summarize(total: int, failures: list[dict]) -> dict:
    return {
        "total": total,
        "passed": total - len(failures),
        "rate": (total - len(failures)) / total if total else 0.0,
        "failures": failures[:15],
    }


def markdown(report: dict) -> str:
    lines = [
        f"# Numeric eval report `{report['commit']}` ({report['split']} split)",
        "",
        "| Eval | passed | total | rate | target | status |",
        "|---|---|---|---|---|---|",
    ]
    for name, target in THRESHOLDS.items():
        result = report["results"][name]
        status = "PASS" if result["rate"] >= target else "FAIL"
        lines.append(
            f"| {name} | {result['passed']} | {result['total']} | {result['rate']:.1%} | {target:.0%} | {status} |"
        )
    lines += [
        "",
        "Source: CVM. Ground truth from `evals/golden.py`, which does not import `metrics/`.",
        "",
    ]
    for name, result in report["results"].items():
        if result.get("failures"):
            lines += (
                [f"## {name} failures (first {len(result['failures'])})", ""]
                + [
                    f"- `{f.get('case')}` {f.get('why') or f.get('got', '')}"
                    for f in result["failures"]
                ]
                + [""]
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    args = parser.parse_args(argv)
    with psycopg.connect(settings.database_url) as conn:
        e1_cases = read_jsonl(GOLDEN / f"golden_numeric_{args.split}.jsonl")
        results = {
            "E1": run_e1(conn, e1_cases),
            "E2": run_e2(
                conn, read_jsonl(GOLDEN / f"golden_derived_{args.split}.jsonl")
            ),
            "E3": run_e3(conn, e1_cases),
            "E4": run_e4(conn, read_jsonl(GOLDEN / "adversarial_cases.jsonl")),
        }
    results["E8"] = run_pytest(
        "E8",
        "tests/test_verifier.py::test_e8_one_hundred_mutants_are_all_rejected_and_correct_answers_raise_no_false_alarm",
    )
    results["E12"] = run_pytest("E12", "tests/test_e12_ingestion.py")
    report = {"commit": git_commit(), "split": args.split, "results": results}
    REPORTS.mkdir(exist_ok=True)
    stem = REPORTS / f"numeric_{report['commit']}_{args.split}"
    stem.with_suffix(".json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    stem.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    failed = [
        name for name, target in THRESHOLDS.items() if results[name]["rate"] < target
    ]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
