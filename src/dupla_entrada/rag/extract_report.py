"""Quality report of the text extraction (card F2-03): `reports/pdf_text_quality.md`.

Run: `uv run python -m dupla_entrada.rag.extract_report [--limit N] [--workers W]`
Counts only the corpus candidates (`v_corpus_candidate`). Source: CVM ("Fonte: CVM").
"""

import argparse
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.ingest.pdf_download import storage_path
from dupla_entrada.rag.extract import (
    MIN_USEFUL_CHARS_PER_PAGE,
    DocQuality,
    extract_pages,
    measure_many,
    useful_chars,
)

PDF_ROOT = Path("data/pdfs")
REPORT = Path("reports/pdf_text_quality.md")


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "-"


def load_sample(conn: psycopg.Connection, limit: int | None, seed: int = 42):
    rows = conn.execute(
        """SELECT DISTINCT ON (sha256) sha256, category FROM ipe_document
           WHERE sequence_no IN (SELECT sequence_no FROM v_corpus_candidate)
             AND download_status = 'ok' AND sha256 IS NOT NULL
           ORDER BY sha256"""
    ).fetchall()
    if limit is not None and limit < len(rows):
        rows = random.Random(seed).sample(rows, limit)
    return rows


def compare_modes(pdfs: list[Path]) -> list[str]:
    lines = [
        "| PDF | Mode | Pages | Lines | Mean line length | Useful chars |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for pdf in pdfs:
        for layout in (False, True):
            pages = extract_pages(pdf, layout=layout)
            text_lines = [ln for p in pages for ln in p.splitlines() if ln.strip()]
            mean_len = (
                statistics.mean(len(ln) for ln in text_lines) if text_lines else 0
            )
            chars = sum(useful_chars(p) for p in pages)
            mode = "-layout" if layout else "default"
            lines.append(
                f"| {pdf.name[:10]} | {mode} | {len(pages)} | {len(text_lines):,} | {mean_len:.0f} | {chars:,} |"
            )
    return lines


def render(results: list[tuple[str, DocQuality]], mode_rows: list[str]) -> str:
    total = len(results)
    by_status = Counter(q.status for _, q in results)
    by_cat: dict[str, Counter] = defaultdict(Counter)
    for cat, q in results:
        by_cat[cat][q.status] += 1
    pages = [c for _, q in results for c in q.chars_per_page]
    pages.sort()

    def q(p: float) -> int:
        return pages[min(len(pages) - 1, int(p * len(pages)))] if pages else 0

    lines = ["# IPE PDF text extraction: quality report", "", "Fonte: CVM (ODbL).", ""]
    lines += [
        f"Sample: {total:,} distinct PDFs, {len(pages):,} pages.",
        f"Suspect page: fewer than {MIN_USEFUL_CHARS_PER_PAGE} letters/digits.",
        "",
    ]
    lines += [
        "## Documents by status",
        "",
        "| Status | Documents | Share |",
        "|---|---:|---:|",
    ]
    for s in ("ok", "partial", "no_text", "error"):
        lines.append(f"| {s} | {by_status[s]:,} | {_pct(by_status[s], total)} |")
    lines += [
        "",
        "## By category (share of documents)",
        "",
        "| Category | Docs | ok | partial | no_text | error |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cat in sorted(by_cat):
        c = by_cat[cat]
        n = sum(c.values())
        lines.append(
            f"| {cat} | {n:,} | {_pct(c['ok'], n)} | {_pct(c['partial'], n)} | "
            f"{_pct(c['no_text'], n)} | {_pct(c['error'], n)} |"
        )
    lines += [
        "",
        "## Useful characters per page (distribution)",
        "",
        "| p5 | p10 | p25 | median | p75 | p95 |",
        "|---:|---:|---:|---:|---:|---:|",
        "| "
        + " | ".join(f"{q(p):,}" for p in (0.05, 0.10, 0.25, 0.5, 0.75, 0.95))
        + " |",
        "",
    ]
    suspect_pages = sum(c < MIN_USEFUL_CHARS_PER_PAGE for c in pages)
    lines += [
        f"Suspect pages: {suspect_pages:,} of {len(pages):,} ({_pct(suspect_pages, len(pages))}).",
        "",
    ]
    # pages in a threshold neighbourhood tell whether 300 sits in a valley or in a crowd
    lines += [
        "Pages near the threshold (how sensitive is 300?):",
        "",
        "| Range | Pages |",
        "|---|---:|",
    ]
    for lo, hi in ((0, 50), (50, 150), (150, 300), (300, 450), (450, 600)):
        lines.append(f"| {lo}-{hi - 1} | {sum(lo <= c < hi for c in pages):,} |")
    lines += ["", "## `-layout` vs default mode", ""] + mode_rows + [""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limit", type=int, default=None, help="random sample size (default: all)"
    )
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    with psycopg.connect(settings.database_url) as conn:
        sample = load_sample(conn, args.limit)
    paths = [storage_path(PDF_ROOT, sha) for sha, _ in sample]
    qualities = measure_many(paths, workers=args.workers)
    results = [(cat, q) for (_, cat), q in zip(sample, qualities, strict=True)]
    mode_paths = [p for p in paths[:5] if p.exists()]
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(render(results, compare_modes(mode_paths)), encoding="utf-8")
    print(f"wrote {REPORT} ({len(results)} PDFs)")


if __name__ == "__main__":
    main()
