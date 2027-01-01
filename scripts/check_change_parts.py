"""Check the parts of the net income and of the gross debt against the raw CVM CSVs (decisions 70, 71).

    uv run python scripts/check_change_parts.py

The expected values come from `evals/golden.py`, which reads the ZIP and does not import `metrics/`.
Every company is checked, not only the covered ones. About a minute: the three files run in parallel.
"""

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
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

TAX = {
    "income_tax": r"Imposto de Renda e Contribuição Social sobre o Lucro",
    "discontinued_operations": r"Resultado Líquido (de|das) Operações Descontinuadas",
}
COMPANY = {
    "operating_result": r"Resultado Antes do Resultado Financeiro e dos Tributos",
    "financial_result": r"Resultado Financeiro",
} | TAX
BANK = {
    "intermediation_result": r"Resultado Bruto (de )?Intermediação Financeira",
    "other_operating_result": r"Outras Despesas( e |/)Receitas Operacionais",
} | TAX
# split -> metric -> the end of the account code, under 2.01.04 (current) and 2.02.01 (non-current)
DEBT = {
    "debt by currency": {"debt_local_currency": ".01.01", "debt_foreign_currency": ".01.02", "debt_debentures": ".02", "debt_leases": ".03"},
    "debt by type": {"debt_loans": ".01", "debt_debentures": ".02", "debt_leases": ".03"},
}  # fmt: skip
FILES = ((2025, "ÚLTIMO", "latest"), (2025, "PENÚLTIMO", "previous"), (2024, "PENÚLTIMO", "previous"))  # fmt: skip


def income_parts(accounts: dict, is_bank: bool) -> dict[str, Decimal] | None:
    found = {}
    for metric, name in (BANK if is_bank else COMPANY).items():
        values = [v for code, (n, v) in accounts.items() if re.fullmatch(r"3\.\d\d", code) and re.fullmatch(name, n)]  # fmt: skip
        if len(values) != 1:
            return None
        found[metric] = values[0]
    return found


def debt_parts(accounts: dict) -> dict[str, dict[str, Decimal] | None]:
    splits: dict[str, dict[str, Decimal] | None] = {}
    for split, codes in DEBT.items():
        pairs = {m: [accounts.get(top + end) for top in ("2.01.04", "2.02.01")] for m, end in codes.items()}  # fmt: skip
        complete = all(None not in pair for pair in pairs.values())
        splits[split] = {m: a[1] + b[1] for m, (a, b) in pairs.items()} if complete else None  # fmt: skip
    splits["debt by term"] = {"debt_current": accounts["2.01.04"][1], "debt_non_current": accounts["2.02.01"][1]}  # fmt: skip
    return splits


def found(conn, cvm: int, metric: str, ref: str, scope: str, period: str) -> bool:
    try:
        calculate(conn, cvm, metric, date.fromisoformat(ref), scope, period=period)
    except MetricError:
        return False
    return True


def check(year: int, order: str, period: str) -> Counter[str]:
    counts: Counter[str] = Counter()
    banks = bank_codes(REGISTRY)
    lines, conflicts = load_lines(Path(f"data/downloads/dfp_cia_aberta_{year}.zip"), order, year)  # fmt: skip
    with psycopg.connect(settings.database_url) as conn:
        for doc, accounts in lines.items():
            cvm, ref, scope, statement = doc
            is_bank = cvm in banks
            if doc in conflicts:
                continue
            if statement == "DRE":
                total = expected_value("net_income", accounts, is_bank)
                splits = {"bank profit" if is_bank else "profit": income_parts(accounts, is_bank)}  # fmt: skip
            elif statement == "BPP" and not is_bank:
                total = expected_value("gross_debt", accounts, False)
                if not total:
                    continue  # no debt, or one of the two lines is missing (then it is None)
                splits = debt_parts(accounts)
            else:
                continue
            seen: dict[str, bool] = {}
            for split, parts in splits.items():
                if parts is None:
                    counts[f"{split}: lines not there"] += 1
                    # the app must not find what this script does not: its name patterns are wider
                    names = BANK if is_bank else COMPANY
                    if statement == "DRE" and all(
                        found(conn, cvm, m, ref, scope, period) for m in names
                    ):
                        counts["LINES ONLY THE APP FINDS"] += 1
                        print("only the app:", cvm, ref, scope, period)
                    continue
                adds_up = sum(parts.values()) == total
                counts[f"{split}: {'adds up' if adds_up else 'does not add up'}"] += 1
                for metric, expected in parts.items():
                    if metric in seen:
                        continue
                    try:
                        got = calculate(conn, cvm, metric, date.fromisoformat(ref), scope, period=period).value  # fmt: skip
                    except MetricError as error:
                        got = type(error).__name__
                    seen[metric] = got == expected
                    counts["VALUES OK" if seen[metric] else "VALUES WRONG"] += 1
                    if not seen[metric]:
                        print(cvm, ref, scope, period, metric, got, expected)
    return counts


def main() -> None:
    with ThreadPoolExecutor(len(FILES)) as pool:
        total = sum(pool.map(lambda f: check(*f), FILES), Counter())
    for name, count in sorted(total.items()):
        print(f"{count:6} {name}")


if __name__ == "__main__":
    main()
