"""E3 cases: multi-company comparisons from the independent golden files (card F3-04).

The expected values come from `golden/golden_numeric_*.jsonl` and `golden_derived_*.jsonl`, which an
independent script built from the raw CSVs (it never imports `metrics/`). A case asks one metric for
three companies in one fiscal year; the graph must fetch all three in parallel and return each value.
"""

import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class Case:
    metric: str
    base_metric: str | None
    fiscal_year: int
    expected: dict[int, Decimal]  # cvm_code -> value


def read_golden(*paths: str) -> list[dict]:
    rows: list[dict] = []
    for path in paths:
        rows += [json.loads(x) for x in Path(path).read_text("utf-8").splitlines() if x]
    return [
        r
        for r in rows
        if r["scope"] == "consolidated" and not r.get("expected_unavailable")
    ]


def build_cases(
    rows: list[dict], size: int = 3, limit_per_metric: int | None = None
) -> list[Case]:
    """Group rows by (metric, base metric, year); take consecutive groups of `size` companies."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["metric"], r.get("base_metric"), int(r["ref_date"][:4]))].append(r)
    cases: list[Case] = []
    taken: dict[str, int] = defaultdict(int)
    for (metric, base, year), members in sorted(
        groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), kv[0][2])
    ):
        members = sorted(members, key=lambda r: r["cvm_code"])
        for i in range(0, len(members) - size + 1, size):
            if limit_per_metric and taken[metric] >= limit_per_metric:
                break
            chunk = members[i : i + size]
            expected = {r["cvm_code"]: Decimal(r["expected_value"]) for r in chunk}
            if len(expected) == size:
                cases.append(Case(metric, base, year, expected))
                taken[metric] += 1
    return cases


def close(actual: Decimal, expected: Decimal) -> bool:
    """Exact for money; ratios may differ in the 28th digit of a Decimal division."""
    return abs(actual - expected) <= Decimal("1e-9") * max(Decimal(1), abs(expected))


def score(case: Case, values: dict[int, Decimal]) -> bool:
    return values.keys() == case.expected.keys() and all(
        close(values[c], v) for c, v in case.expected.items()
    )
