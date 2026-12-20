"""D-06: does the PENULTIMO column of the 2025 DFP differ from the ULTIMO of the 2024 DFP? (analysis only)

For FY2024 every company has two values: the ULTIMO of its 2024 document and the PENULTIMO
(comparative) printed in its 2025 document. When they differ, the company restated the year.
Reads the raw CSVs of both ZIPs (highest VERSAO per CD_CVM and year, ESCALA_MOEDA applied, Decimal).
Writes `reports/d06_restatement.md`. Source: CVM ("Fonte: CVM").
"""

import csv
import io
import zipfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

FILES = ["BPA_con", "BPP_con", "DRE_con"]
SCALE = {"MIL": Decimal(1000), "UNIDADE": Decimal(1)}


def rows(zip_path: str, statement: str, year: str):
    with zipfile.ZipFile(zip_path) as z:
        name = f"dfp_cia_aberta_{statement}_{year}.csv"
        with z.open(name) as f:
            yield from csv.DictReader(
                io.TextIOWrapper(f, "latin-1", newline=""), delimiter=";"
            )


def load(zip_path: str, statement: str, year: str, column: str) -> dict[tuple, Decimal]:
    best: dict[str, int] = defaultdict(
        int
    )  # highest version per company and fiscal-year end
    data: dict[tuple, tuple[int, Decimal]] = {}
    for r in rows(zip_path, statement, year):
        if r["ORDEM_EXERC"] != column:
            continue
        version = int(r["VERSAO"])
        key = (r["CD_CVM"], r["DT_FIM_EXERC"], r["CD_CONTA"])
        value = Decimal(r["VL_CONTA"] or "0") * SCALE[r["ESCALA_MOEDA"]]
        if key not in data or version > data[key][0]:
            data[key] = (version, value)
        best[key[0]] = max(best[key[0]], version)
    return {k: v for k, (_, v) in data.items()}


def main() -> None:
    z24, z25 = (
        "data/downloads/dfp_cia_aberta_2024.zip",
        "data/downloads/dfp_cia_aberta_2025.zip",
    )
    lines = ["# D-06: 2024 ULTIMO (2024 DFP) against 2024 PENULTIMO (2025 DFP)", ""]
    lines += [
        "| statement | compared | equal | differ | companies with a difference |",
        "|---|---|---|---|---|",
    ]
    examples = []
    for st in FILES:
        old = load(z24, st, "2024", "ÚLTIMO")
        new = load(z25, st, "2025", "PENÚLTIMO")
        common = old.keys() & new.keys()
        diff = [k for k in common if old[k] != new[k]]
        companies = {k[0] for k in diff}
        lines.append(
            f"| {st} | {len(common)} | {len(common) - len(diff)} | {len(diff)} | {len(companies)} |"
        )
        for k in sorted(diff, key=lambda k: -abs(old[k] - new[k]))[:5]:
            examples.append(f"| {st} | {k[0]} | {k[2]} | {old[k]:,} | {new[k]:,} |")
    lines += [
        "",
        "Largest differences:",
        "",
        "| statement | CD_CVM | account | 2024 ULTIMO | 2025 PENULTIMO |",
        "|---|---|---|---|---|",
        *examples,
    ]
    Path("reports/d06_restatement.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
