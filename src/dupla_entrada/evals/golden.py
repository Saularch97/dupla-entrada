"""Golden set for the numeric evals (card F1-13), built INDEPENDENTLY of `metrics/`.

    uv run python -m dupla_entrada.evals.golden

Reads the raw CVM CSVs from the ZIP with the standard `csv` module. It imports nothing from
`dupla_entrada.metrics`, the database or the loader: that is what makes E1 to E3 a real test and not a
mirror of the code under test. (tests/test_golden.py fails if someone adds such an import.)

What it can catch: errors of plumbing (scale, period, version, join, scope). What it CANNOT catch: a wrong
account RULE, because it re-implements the same rules in simple form. The 30 hand-checked values
(golden/manual_validation.md) cover that.

Cases where the raw file itself has two different values for the same key are left out and counted: the
loader refuses them too (see data/rejects).
"""

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ZIP_PATH = Path("data/downloads/dfp_cia_aberta_2025.zip")
REGISTRY = Path("data/samples/cad_cia_aberta.csv")
OUT_DIR = Path("golden")
LATEST = "ÚLTIMO"
SCOPES = (("con", "consolidated"), ("ind", "individual"))
METRICS = ("net_income", "equity", "total_assets", "cash", "revenue", "gross_debt")
BANK_METRICS = (
    "net_income",
    "equity",
    "total_assets",
    "cash",
)  # RN-10: the others do not apply to banks


def is_test_company(cvm_code: int) -> bool:
    """Split by company, never by row: the same company must not be in dev and test. ~20% go to test."""
    return int(hashlib.sha1(str(cvm_code).encode()).hexdigest(), 16) % 5 == 0


def read_statement(
    zip_path: Path,
    statement: str,
    scope_code: str,
    year: int = 2025,
    order: str = LATEST,
) -> list[dict]:
    name = f"dfp_cia_aberta_{statement}_{scope_code}_{year}.csv"
    with zipfile.ZipFile(zip_path) as archive:
        text = io.TextIOWrapper(archive.open(name), encoding="latin-1", newline="")
        return [
            r for r in csv.DictReader(text, delimiter=";") if r["ORDEM_EXERC"] == order
        ]


def bank_codes(registry_path: Path) -> set[int]:
    """A bank is a company whose registry sector is exactly 'Bancos' (RN-08)."""
    with registry_path.open(encoding="latin-1", newline="") as file:
        return {
            int(r["CD_CVM"])
            for r in csv.DictReader(file, delimiter=";")
            if r["SETOR_ATIV"] == "Bancos"
        }


Line = tuple[str, str, Decimal]  # account code, account name, value in reais


def load_lines(
    zip_path: Path, order: str = LATEST, year: int = 2025
) -> tuple[dict, set]:
    """lines[(cvm, ref_date, scope, statement)] = {account_code: (name, value)}, highest version only.

    Also returns the keys that the raw file contradicts itself on (two values, same key).
    """
    best_version: dict[tuple, int] = {}
    raw: dict[tuple, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    names: dict[tuple, str] = {}
    for statement in ("BPA", "BPP", "DRE"):
        for scope_code, scope in SCOPES:
            for row in read_statement(zip_path, statement, scope_code, year, order):
                cvm, ref, version = (
                    int(row["CD_CVM"]),
                    row["DT_REFER"],
                    int(row["VERSAO"]),
                )
                doc = (cvm, ref, scope, statement)
                if version < best_version.get(doc, 0):
                    continue
                if version > best_version.get(doc, 0):
                    best_version[doc] = version
                    raw[doc].clear()
                scale = 1000 if row["ESCALA_MOEDA"] == "MIL" else 1
                raw[doc][row["CD_CONTA"]].add(Decimal(row["VL_CONTA"]) * scale)
                names[doc + (row["CD_CONTA"],)] = row["DS_CONTA"]
    conflicts = {
        doc
        for doc, accounts in raw.items()
        if any(len(v) > 1 for v in accounts.values())
    }
    lines = {
        doc: {
            code: (names[doc + (code,)], next(iter(values)))
            for code, values in accounts.items()
        }
        for doc, accounts in raw.items()
    }
    return lines, conflicts


def expected_value(
    metric: str, accounts: dict[str, tuple[str, Decimal]], is_bank: bool
) -> Decimal | None:
    """The value, or None when the company simply does not have the account (that is an expected outcome too)."""
    if metric == "net_income":
        level2 = sorted(
            c for c in accounts if re.fullmatch(r"3\.\d\d", c) and c != "3.99"
        )
        return (
            accounts[level2[-1]][1]
            if level2
            and re.search(r"lucro|preju", accounts[level2[-1]][0], re.IGNORECASE)
            else None
        )
    if metric == "equity":
        found = [
            c
            for c in accounts
            if re.fullmatch(r"2\.\d\d", c)
            and re.search(r"patrim.nio l.quido", accounts[c][0], re.IGNORECASE)
        ]
        return accounts[found[0]][1] if len(found) == 1 else None
    if metric == "total_assets":
        return (
            accounts["1"][1]
            if "1" in accounts
            and re.search(r"ativo total", accounts["1"][0], re.IGNORECASE)
            else None
        )
    if metric == "cash":
        code = "1.01" if is_bank else "1.01.01"
        return (
            accounts[code][1]
            if code in accounts
            and re.search(r"caixa", accounts[code][0], re.IGNORECASE)
            else None
        )
    if metric == "revenue":
        ok = "3.01" in accounts and re.search(
            r"venda de bens", accounts["3.01"][0], re.IGNORECASE
        )
        return accounts["3.01"][1] if ok else None
    if metric == "gross_debt":
        parts = [accounts.get(c) for c in ("2.01.04", "2.02.01")]
        if all(p and re.search(r"empr.stimos", p[0], re.IGNORECASE) for p in parts):
            return sum((p[1] for p in parts if p), Decimal(0))
        return None
    raise ValueError(metric)


STATEMENT_OF = {
    "net_income": ("DRE",),
    "revenue": ("DRE",),
    "equity": ("BPP",),
    "gross_debt": ("BPP",),
    "total_assets": ("BPA",),
    "cash": ("BPA",),
}


def build_cases(
    zip_path: Path = ZIP_PATH, registry: Path = REGISTRY
) -> tuple[list[dict], dict]:
    lines, conflicts = load_lines(zip_path)
    banks = bank_codes(registry)
    companies = sorted({(cvm, ref) for cvm, ref, _, _ in lines})
    cases, skipped = [], {"conflict": 0}
    for cvm, ref in companies:
        # RN-06: consolidated by default, individual only when the company has no consolidated statements.
        scope = (
            "consolidated"
            if any(
                (cvm, ref, "consolidated", s) in lines for s in ("DRE", "BPP", "BPA")
            )
            else "individual"
        )
        is_bank = cvm in banks
        for metric in BANK_METRICS if is_bank else METRICS:
            statement = STATEMENT_OF[metric][0]
            doc = (cvm, ref, scope, statement)
            if doc in conflicts:
                skipped["conflict"] += 1
                continue
            value = expected_value(metric, lines.get(doc, {}), is_bank)
            cases.append(
                {
                    "case_id": f"{cvm}-{ref}-{metric}-{scope}", "cvm_code": cvm, "metric": metric, "ref_date": ref, "scope": scope,
                    "expected_value": None if value is None else str(value), "expected_unavailable": value is None,
                }
            )  # fmt: skip
    return cases, skipped


def build_derived_cases(
    zip_path: Path = ZIP_PATH, registry: Path = REGISTRY
) -> list[dict]:
    """E2: net_margin, roe and yoy_growth computed here from raw values, with plain Decimal arithmetic."""
    now, conflicts = load_lines(zip_path)
    before, conflicts_before = load_lines(zip_path, order="PENÚLTIMO")
    banks = bank_codes(registry)
    cases = []
    for cvm, ref in sorted({(c, r) for c, r, _, _ in now}):
        scope = (
            "consolidated"
            if any((cvm, ref, "consolidated", s) in now for s in ("DRE", "BPP", "BPA"))
            else "individual"
        )
        is_bank = cvm in banks

        def value(
            metric: str,
            lines: dict,
            bad: set,
            _cvm=cvm,
            _ref=ref,
            _scope=scope,
            _bank=is_bank,
        ) -> Decimal | None:
            doc = (_cvm, _ref, _scope, STATEMENT_OF[metric][0])
            return (
                None
                if doc in bad
                else expected_value(metric, lines.get(doc, {}), _bank)
            )

        net = value("net_income", now, conflicts)
        revenue, equity = (
            value("revenue", now, conflicts),
            value("equity", now, conflicts),
        )
        net_before = value("net_income", before, conflicts_before)
        wanted = {
            "net_margin": None
            if is_bank or net is None or not revenue
            else net / revenue,
            "roe": None
            if net is None or equity is None or equity <= 0
            else net / equity,
            "yoy_growth": None
            if net is None or not net_before
            else (net - net_before) / abs(net_before),
        }
        for metric, expected in wanted.items():
            if expected is not None:
                cases.append({"case_id": f"{cvm}-{ref}-{metric}-{scope}", "cvm_code": cvm, "metric": metric, "ref_date": ref,
                              "scope": scope, "base_metric": "net_income" if metric == "yoy_growth" else None,
                              "expected_value": str(expected)})  # fmt: skip
    return cases


def write_golden(out_dir: Path = OUT_DIR) -> dict:
    cases, skipped = build_cases()
    out_dir.mkdir(exist_ok=True)
    split = {
        "dev": [c for c in cases if not is_test_company(c["cvm_code"])],
        "test": [c for c in cases if is_test_company(c["cvm_code"])],
    }
    for name, rows in split.items():
        (out_dir / f"golden_numeric_{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )
    derived = build_derived_cases()
    for name, is_test in (("dev", False), ("test", True)):
        rows = [c for c in derived if is_test_company(c["cvm_code"]) == is_test]
        (out_dir / f"golden_derived_{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )
    return {
        "dev": len(split["dev"]),
        "test": len(split["test"]),
        "unavailable": sum(c["expected_unavailable"] for c in cases),
        "derived": len(derived),
        **skipped,
    }


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    print(write_golden())
