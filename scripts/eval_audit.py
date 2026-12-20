"""E5: auditor's opinion eval (card F2-11).

    uv run python scripts/eval_audit.py            # dev
    uv run python scripts/eval_audit.py --test     # test, once (frozen file, one report)

1. Class: `get_audit_report` against the golden class from the raw CSV. Target 100%.
2. Refusal: a company or year without a report gives an explicit error, never a guess.
3. Citation, for modified opinions only (RAG explains, SQL classifies): the cited passages come
   from the right report, and one of the top 3 is in the opinion / basis-for-opinion section and
   says why. A sheet of 10 cases to check by hand is written for the dev run.
Writes `reports/e5_<split>.md`. Source: CVM ("Fonte: CVM").
"""

import argparse
import hashlib
import json
import re
from datetime import date
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.audit_explain import explain_opinion
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.hybrid import configure_session
from dupla_entrada.rag.rerank import Reranker
from dupla_entrada.tools import core

GOLDEN = Path("golden")
REASON = re.compile(
    r"ressalva|exceto|abstenç|n[ãa]o expressamos|adversa|n[ãa]o ?conformidade|"
    r"n[ãa]o foi poss[ií]vel|desfavor",
    re.IGNORECASE,
)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]


def passage_ok(case: dict, passages: list[dict], has_basis: bool) -> dict[str, bool]:
    """Automatic checks. `basis` is only demanded when the report has a basis section."""
    origin = f"audit:{case['cvm_code']}:{case['ref_date']}:auditor_report"
    return {
        "right report": bool(passages) and all(p["origin"] == origin for p in passages),
        "basis section (reports that have one)": not has_basis
        or all(p["section"] == "basis_for_opinion" for p in passages),
        "text says it is a modification": any(
            REASON.search(p["text"]) for p in passages
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    split = "test" if parser.parse_args().test else "dev"
    report = Path(f"reports/e5_{split}.md")
    if split == "test":
        expected = (GOLDEN / "e5_test.sha256").read_text().split()[0]
        if (
            hashlib.sha256((GOLDEN / "e5_test.jsonl").read_bytes()).hexdigest()
            != expected
        ):
            raise SystemExit("e5_test changed since it was frozen")
        if report.exists():
            raise SystemExit(f"{report} exists: the test split is reported once")
    cases = read_jsonl(GOLDEN / f"e5_{split}.jsonl")
    embedder, reranker = Embedder(VOYAGE_4), Reranker()
    wrong, sheet, citation = [], [], {}
    without_basis = 0
    modified = [c for c in cases if c["expected"] != "unqualified"]
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)

        def explainer(cvm_code: int, ref: date) -> list:
            return explain_opinion(conn, embedder, reranker, cvm_code, ref)

        for case in cases:
            result = core.get_audit_report(conn, case["cvm_code"], case["year"])
            if result.get("opinion") != case["expected"]:
                wrong.append((case, result))
        for case in modified:
            result = core.get_audit_report(
                conn, case["cvm_code"], case["year"], explainer
            )
            origin = f"audit:{case['cvm_code']}:{case['ref_date']}:auditor_report"
            has_basis = bool(
                conn.execute(
                    "SELECT 1 FROM chunk WHERE origin = %s AND ref = 'basis_for_opinion' LIMIT 1",
                    (origin,),
                ).fetchone()
            )
            without_basis += not has_basis
            for name, ok in passage_ok(case, result["passages"], has_basis).items():
                citation[name] = citation.get(name, 0) + ok
            sheet.append((case, result["passages"]))
        unknown_company = core.get_audit_report(conn, 1, 2025)
        unknown_year = core.get_audit_report(conn, cases[0]["cvm_code"], 1999)
    n, m = len(cases), len(modified)
    kinds = {
        k: sum(c["expected"] == k for c in cases)
        for k in ("unqualified", "qualified", "disclaimer", "adverse")
    }
    lines = [
        f"# E5 auditor's opinion, {split} (F2-11)",
        "",
        f"{n} cases ({kinds}). Class from SQL (`TP_RELAT_AUD`), golden from the raw CSV.",
        "",
        f"- **Class correct: {n - len(wrong)}/{n}** (target 100%)",
        f"- Unknown company -> `{unknown_company.get('type')}`; year without report -> `{unknown_year.get('type')}` (explicit errors)",
        f"- Citations, {m} modified opinions, top 3 passages each (automatic checks):",
        *[f"  - {name}: {hits}/{m}" for name, hits in citation.items()],
        (
            f"  - {without_basis}/{m} modified reports have no basis section (sectioner fallback): "
            "searched over the whole report"
        ),
    ]
    for case, result in wrong:
        lines.append(
            f"- WRONG {case['company']}: expected {case['expected']}, got {result}"
        )
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if split == "dev":
        sample = sheet[:: max(1, len(sheet) // 10)][:10]
        out = ["# E5: 10 citations to check by hand (dev)", ""]
        for case, passages in sample:
            top = passages[0] if passages else None
            out += [
                f"## {case['company']} ({case['expected']}, {case['ref_date']})",
                f"chunk `{top['chunk_id'] if top else '-'}`, section `{top['section'] if top else '-'}`",
                "",
                "> " + " ".join((top["text"] if top else "NO PASSAGE").split())[:700],
                "",
            ]
        Path("reports/e5_citations_manual.md").write_text(
            "\n".join(out) + "\n", encoding="utf-8"
        )
    print("\n".join(lines))


if __name__ == "__main__":
    main()
