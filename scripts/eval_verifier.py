"""E8 report: mutants rejected and false-alarm rate of the numeric verifier.

uv run python scripts/eval_verifier.py
"""

import sys
from collections import Counter

sys.path.insert(0, "src")
sys.path.insert(0, "tests")

from test_verifier import CORRECT_ANSWERS, RESULTS

from dupla_entrada.evals.mutants import mutate
from dupla_entrada.verify.numbers import verify


def main() -> None:
    results = list(RESULTS.values())
    mutants = [m for answer in CORRECT_ANSWERS for m in mutate(answer)]
    rejected = Counter(m.kind for m in mutants if not verify(m.text, results).ok)
    total = Counter(m.kind for m in mutants)
    print("E8: mutants rejected / generated")
    for kind in total:
        print(f"  {kind:7} {rejected[kind]:>3}/{total[kind]:<3}")
    print(f"  TOTAL   {sum(rejected.values())}/{len(mutants)}")
    alarms = [a for a in CORRECT_ANSWERS if not verify(a, results).ok]
    print(f"False alarms on correct answers: {len(alarms)}/{len(CORRECT_ANSWERS)}")

    # What the verifier does NOT catch: a real number attached to the wrong thing.
    wrong_metric = "O patrimônio líquido do Itaú foi de R$ 45,85 bilhões."  # that is the net income
    wrong_company = "O lucro líquido da Vale foi de R$ 45,85 bilhões."  # that is Itaú's
    print("Known blind spots (should be rejected, are accepted):")
    for text in (wrong_metric, wrong_company):
        print(f"  accepted={verify(text, results).ok}: {text}")


if __name__ == "__main__":
    main()
