"""E10 metrics (card F3-02): routing accuracy and a confusion matrix. Pure, no LLM."""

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
