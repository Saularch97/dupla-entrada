"""E10 metrics (card F3-02): routing accuracy and a confusion matrix. Pure, no LLM."""

import math
from collections import Counter

LABELS = ("numeric", "textual", "mixed", "out_of_scope", "company_list")


def confusion(pairs: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
    """(expected, predicted) -> count."""
    return dict(Counter(pairs))


def accuracy(pairs: list[tuple[str, str]]) -> float:
    return sum(e == p for e, p in pairs) / len(pairs) if pairs else 0.0


def matrix_table(pairs: list[tuple[str, str]]) -> str:
    counts = confusion(pairs)
    head = "| expected \\ predicted | " + " | ".join(LABELS) + " |"
    rows = [head, "|---|" + "---|" * len(LABELS)]
    for expected in LABELS:
        cells = [str(counts.get((expected, predicted), 0)) for predicted in LABELS]
        rows.append(f"| {expected} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def sql_free(trajectory: list[str]) -> bool:
    """E10's second check: a path that is not numeric/mixed never visits a numeric node."""
    return not {"plan_metrics", "get_metric", "sanity_check"} & set(trajectory)


def false_refusals(pairs: list[tuple[str, str]]) -> int:
    """Valid questions that were refused: the one way the gate can make an answer worse."""
    return sum(e != "out_of_scope" and p == "out_of_scope" for e, p in pairs)


def refusal_recall(pairs: list[tuple[str, str]]) -> float:
    refused = [p for e, p in pairs if e == "out_of_scope"]
    return refused.count("out_of_scope") / len(refused) if refused else 0.0


def brier(scored: list[tuple[float, bool]]) -> float:
    """Calibration of P(out_of_scope): mean squared error against what happened (0 is perfect)."""
    return sum((p - truth) ** 2 for p, truth in scored) / len(scored) if scored else 0.0


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile, q in (0, 1]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(math.ceil(q * len(ordered)), 1) - 1]
