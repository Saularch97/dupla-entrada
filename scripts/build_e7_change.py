"""Frozen test for "why did it change" questions: the true direction from the raw CVM CSVs.

    uv run python scripts/build_e7_change.py e7_change_test      # refuses to overwrite a frozen file
    uv run python scripts/build_e7_change.py e7_change_test_2

The dev questions (`eval_mixed.py`) ask about net income in 2025. These ask what was never used to tune
the prompt or the evidence filter: revenue in 2025 and net income in 2024, plus net income in 2025 for
the covered companies left out of dev. The split is by question, not by company: documents cover only
30 companies. The year comes from `DT_REFER`, after checking that it is the fiscal year end
(`DT_FIM_EXERC`) in every row used: Jalles Machado ends its year in March. Uses `evals.golden`, which does not import `metrics/`. Source: CVM ("Fonte: CVM").
"""

import csv
import hashlib
import json
import sys
from pathlib import Path

from dupla_entrada.evals.golden import (
    REGISTRY,
    STATEMENT_OF,
    bank_codes,
    expected_value,
    load_lines,
    read_statement,
)

SETS = {
    "e7_change_test": ((2025, "revenue"), (2024, "net_income"), (2025, "net_income")),
    # the first set was used for decisions 68 and 69
    "e7_change_test_2": ((2024, "revenue"), (2025, "gross_debt")),
    # and the second for 69 and 71: only metrics never asked about before are left
    "e7_change_test_3": ((2024, "equity"), (2025, "cash")),
}
NOUN = {
    "net_income": "o lucro líquido",
    "revenue": "a receita",
    "gross_debt": "a dívida bruta",
    "equity": "o patrimônio líquido",
    "cash": "o caixa",
}
TEMPLATES = (
    "Por que {noun} da {c} mudou em {y}?",
    "O que explica a variação d{noun} da {c} em {y}?",
    "Como {noun} da {c} evoluiu em {y} e por quê?",
)


def check_fiscal_years(path: Path, year: int, codes: set[int]) -> None:
    """Stop if `DT_REFER` is not the fiscal year end, or the comparison column is not the year before."""
    for order, back in (("ÚLTIMO", 0), ("PENÚLTIMO", 1)):
        for row in read_statement(path, "DRE", "con", year, order):
            ref, end = row["DT_REFER"], row["DT_FIM_EXERC"]
            expected = f"{int(ref[:4]) - back}{ref[4:]}"
            if int(row["CD_CVM"]) in codes and end != expected:
                raise SystemExit(f"{row['CD_CVM']} {ref}: fiscal year end is {end}")


def directions(year: int, metric: str) -> dict[int, str]:
    """{cvm_code: "up" | "down"}, consolidated. Companies without both values, or equal, are left out."""
    path = Path(f"data/downloads/dfp_cia_aberta_{year}.zip")
    now, bad_now = load_lines(path, year=year)
    before, bad_before = load_lines(path, order="PENÚLTIMO", year=year)
    banks = bank_codes(REGISTRY)
    found = {}
    for doc, accounts in now.items():
        cvm, ref, scope, statement = doc
        if (
            scope != "consolidated"
            or statement != STATEMENT_OF[metric][0]
            or not ref.startswith(str(year))
            or doc in bad_now | bad_before
            or (metric in ("revenue", "gross_debt") and cvm in banks)
        ):
            continue
        new = expected_value(metric, accounts, cvm in banks)
        old = expected_value(metric, before.get(doc, {}), cvm in banks)
        if new is not None and old is not None and new != old:
            found[cvm] = "up" if new > old else "down"
    return found


def main(name: str, folder: Path = Path("golden")) -> None:
    out, digest = folder / f"{name}.jsonl", folder / f"{name}.sha256"
    if digest.exists():
        raise SystemExit(f"{name} is frozen; delete the .sha256 on purpose to rebuild")
    with Path("seeds/mvp_universe.csv").open(encoding="utf-8") as file:
        names = {int(r["cvm_code"]): r["name"] for r in csv.DictReader(file)}
    dev = {
        r["cvm_code"]
        for r in map(json.loads, Path("golden/golden_derived_dev.jsonl").read_text("utf-8").splitlines())
        if r["metric"] == "yoy_growth" and r["scope"] == "consolidated"
    }  # fmt: skip
    cases = []
    for year in (2024, 2025):
        path = Path(f"data/downloads/dfp_cia_aberta_{year}.zip")
        check_fiscal_years(path, year, set(names))
    for year, metric in SETS[name]:
        truth = directions(year, metric)
        for code, company in names.items():
            if (
                code not in truth
                or (year, metric) == (2025, "net_income")
                and code in dev
            ):
                continue
            template = TEMPLATES[len(cases) % len(TEMPLATES)]
            cases.append(
                {
                    "case_id": f"{code}-{year}-{metric}",
                    "group": f"{metric} {year}",
                    "metric": metric,
                    "question": template.format(noun=NOUN[metric], c=company, y=year),
                    "direction": truth[code],
                }
            )
    out.write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), "utf-8"
    )
    digest.write_text(
        f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", "utf-8"
    )
    print(len(cases), "cases")


if __name__ == "__main__":
    main(sys.argv[1])
