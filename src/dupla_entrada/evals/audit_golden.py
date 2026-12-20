"""Golden set for E5 (auditor's opinion), built from the raw CVM CSVs (card F2-11).

Independent of the code under test: it does not import `rag/` loaders, `tools/` or `metrics/`.
The class is `TP_RELAT_AUD` of the highest `VERSAO` of each (company, fiscal year end); the
company code comes from `CD_CVM` of the statement files, not from the database mapping that the
loader used. Cases: every modified opinion plus a seeded sample of unqualified ones.
Source: CVM ("Fonte: CVM").
"""

import csv
import io
import random
import zipfile
from pathlib import Path

CLASS_OF = {
    "Sem Ressalva": "unqualified",
    "Com Ressalva": "qualified",
    "Negativa de Opinião": "disclaimer",
    "Adverso": "adverse",
}
AUDITOR = "Relatório do Auditor Independente"
STATEMENT_FILES = ("dfp_cia_aberta_BPA_con_2025.csv", "dfp_cia_aberta_BPA_ind_2025.csv")


def _rows(z: zipfile.ZipFile, name: str):
    with z.open(name) as raw:
        yield from csv.DictReader(
            io.TextIOWrapper(raw, encoding="latin-1"), delimiter=";"
        )


def cvm_codes(z: zipfile.ZipFile) -> dict[tuple[str, str], set[int]]:
    """(CNPJ, DT_REFER) -> the CD_CVM values seen in the statements."""
    found: dict[tuple[str, str], set[int]] = {}
    for name in STATEMENT_FILES:
        for r in _rows(z, name):
            found.setdefault((r["CNPJ_CIA"], r["DT_REFER"]), set()).add(
                int(r["CD_CVM"])
            )
    return found


def all_opinions(zip_path: Path) -> tuple[list[dict], int]:
    """Every current (company, fiscal year end) opinion, and how many keys were ambiguous."""
    with zipfile.ZipFile(zip_path) as z:
        codes = cvm_codes(z)
        latest: dict[tuple[str, str], tuple[int, str, str]] = {}
        for r in _rows(z, "dfp_cia_aberta_parecer_2025.csv"):
            if r["TP_PARECER_DECL"] != AUDITOR:
                continue
            key = (r["CNPJ_CIA"], r["DT_REFER"])
            version = int(r["VERSAO"])
            if key not in latest or version > latest[key][0]:
                latest[key] = (version, r["TP_RELAT_AUD"], r["DENOM_CIA"])
    cases, ambiguous = [], 0
    for (cnpj, ref), (version, source_class, name) in sorted(latest.items()):
        candidates = codes.get((cnpj, ref), set())
        if len(candidates) != 1 or source_class not in CLASS_OF:
            ambiguous += 1
            continue
        cases.append(
            {
                "cvm_code": next(iter(candidates)),
                "company": name,
                "ref_date": ref,
                "year": int(ref[:4]),
                "version": version,
                "expected": CLASS_OF[source_class],
            }
        )
    return cases, ambiguous


def build_cases(
    zip_path: Path, unqualified_sample: int = 60, seed: int = 5
) -> tuple[list[dict], int]:
    cases, ambiguous = all_opinions(zip_path)
    modified = [c for c in cases if c["expected"] != "unqualified"]
    clean = [c for c in cases if c["expected"] == "unqualified"]
    sample = random.Random(seed).sample(clean, min(unqualified_sample, len(clean)))
    return sorted(modified + sample, key=lambda c: c["cvm_code"]), ambiguous
