"""Hit table and threshold grid for entity resolution (card F1-08).

    uv run python scripts/eval_resolve.py

Runs the 30 names of tests/data/entity_names.csv against the real database. Outcomes:
  correct         = the expected decision
  wrong_resolved  = answered with a WRONG company, or answered when it should have asked: the costly error
  over_asked      = asked the user when one company was expected (annoying, but safe)
  missed          = NotFound when a company was expected
"""

import csv
import itertools
import sys
from pathlib import Path

sys.path.insert(0, "src")

from dupla_entrada.config import settings
from dupla_entrada.db.conn import get_conn
from dupla_entrada.entities.resolve import (
    ACCEPT,
    FLOOR,
    MARGIN,
    Ambiguous,
    NotFound,
    Resolved,
    candidates,
    decide,
)  # fmt: skip

CASES = Path("tests/data/entity_names.csv")


def outcome(expected: str, decision) -> str:
    if expected == "AMBIGUOUS":
        return (
            "correct"
            if isinstance(decision, Ambiguous)
            else "wrong_resolved"
            if isinstance(decision, Resolved)
            else "missed"
        )
    if expected == "NOTFOUND":
        return (
            "correct"
            if isinstance(decision, NotFound)
            else "wrong_resolved"
            if isinstance(decision, Resolved)
            else "over_asked"
        )
    if isinstance(decision, Resolved):
        return (
            "correct"
            if decision.candidate.cvm_code == int(expected)
            else "wrong_resolved"
        )
    return "over_asked" if isinstance(decision, Ambiguous) else "missed"


def label(decision) -> str:
    if isinstance(decision, Resolved):
        c = decision.candidate
        return f"-> {c.cvm_code} {c.name[:28]} ({c.via} {c.score:.2f})"
    if isinstance(decision, Ambiguous):
        return "ambiguous: " + ", ".join(
            str(c.cvm_code) for c in decision.candidates[:4]
        )
    return "not found"


def main() -> None:
    cases = list(csv.DictReader(CASES.open(encoding="utf-8")))
    with get_conn(settings.database_url) as conn:
        found = {
            row["name"]: candidates(conn, row["name"], floor=0.3) for row in cases
        }  # low floor: the grid raises it

    print(f"Defaults: floor={FLOOR} accept={ACCEPT} margin={MARGIN}\n")
    hits = 0
    for row in cases:
        decision = decide(found[row["name"]])
        result = outcome(row["expected"], decision)
        hits += result == "correct"
        print(
            f"{'OK ' if result == 'correct' else 'ERR'} {row['name'][:26]:26} expected={row['expected']:9} {label(decision)}"
        )
    print(f"\n{hits}/{len(cases)} correct with the defaults\n")

    print("floor accept margin | correct wrong_resolved over_asked missed")
    rows = []
    for floor, accept, margin in itertools.product(
        (0.3, 0.4, 0.5), (0.5, 0.6, 0.7, 0.8, 0.9), (0.0, 0.05, 0.1, 0.15, 0.25)
    ):
        tally = dict.fromkeys(("correct", "wrong_resolved", "over_asked", "missed"), 0)
        for row in cases:
            tally[
                outcome(
                    row["expected"],
                    decide(
                        found[row["name"]], floor=floor, accept=accept, margin=margin
                    ),
                )
            ] += 1
        rows.append((floor, accept, margin, tally))
    rows.sort(key=lambda r: (r[3]["wrong_resolved"], -r[3]["correct"], r[3]["missed"]))
    for floor, accept, margin, t in rows[:12]:
        print(
            f"{floor:>5} {accept:>6} {margin:>6} | {t['correct']:>7} {t['wrong_resolved']:>14} {t['over_asked']:>10} {t['missed']:>6}"
        )


if __name__ == "__main__":
    main()
