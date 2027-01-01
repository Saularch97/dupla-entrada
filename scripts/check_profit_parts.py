"""Check the parts of the net income against the raw CVM CSVs, for every company (decision 70).

    uv run python scripts/check_profit_parts.py

The expected values come from `evals/golden.py`, which reads the ZIP and does not import `metrics/`.
"""

import re
from collections import Counter
from datetime import date
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.golden import (
    REGISTRY,
    bank_codes,
    expected_value,
    load_lines,
)
from dupla_entrada.metrics.model import MetricError
from dupla_entrada.metrics.service import calculate

NAMES = {
    "operating_result": "Resultado Antes do Resultado Financeiro e dos Tributos",
    "financial_result": "Resultado Financeiro",
    "income_tax": "Imposto de Renda e Contribuição Social sobre o Lucro",
    "discontinued_operations": "Resultado Líquido de Operações Descontinuadas",
}
ZIP = "data/downloads/dfp_cia_aberta_{}.zip"


def selectors_found(conn, cvm: int, ref: str, scope: str, period: str) -> int:
    """How many parts the app finds in a statement without the four names: below 4, no sentence."""
    found = 0
    for metric in NAMES:
        try:
            calculate(conn, cvm, metric, date.fromisoformat(ref), scope, period=period)
            found += 1
        except MetricError:
            pass
    return found


def main() -> None:
    banks = bank_codes(REGISTRY)
    counts: Counter[str] = Counter()
    with psycopg.connect(settings.database_url) as conn:
        for year in (2024, 2025):
            for order, period in (("ÚLTIMO", "latest"), ("PENÚLTIMO", "previous")):
                if (year, period) == (2024, "latest"):
                    continue  # D-06: these are read from the DFP of 2025 ("previous")
                lines, conflicts = load_lines(Path(ZIP.format(year)), order, year)
                for doc, accounts in lines.items():
                    cvm, ref, scope, statement = doc
                    if statement != "DRE" or cvm in banks or doc in conflicts:
                        continue
                    level2 = {
                        name: value
                        for code, (name, value) in accounts.items()
                        if re.fullmatch(r"3\.\d\d", code)
                    }
                    if not set(NAMES.values()) <= set(level2):
                        counts["another account plan, skipped"] += 1
                        got = selectors_found(conn, cvm, ref, scope, period)
                        print(
                            f"skipped: {cvm} {ref} {scope} {period}, parts found: {got}/4"
                        )
                        continue
                    total = 0
                    for metric, name in NAMES.items():
                        total += level2[name]
                        try:
                            got = calculate(conn, cvm, metric, date.fromisoformat(ref), scope, period=period).value  # fmt: skip
                        except MetricError as error:
                            got = type(error).__name__
                        ok = got == level2[name]
                        counts["value ok" if ok else "VALUE WRONG"] += 1
                        if not ok:
                            print(cvm, ref, scope, period, metric, got, level2[name])
                    same = total == expected_value("net_income", accounts, False)
                    counts["adds up" if same else "DOES NOT ADD UP"] += 1
    print(dict(counts))


if __name__ == "__main__":
    main()
