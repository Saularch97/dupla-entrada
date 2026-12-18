"""Chunking experiment (card F2-05): the 3 strategies on the same 20 IPE documents.

Run: `uv run python scripts/chunking_experiment.py` -> `reports/chunking_experiment.md`.
Reads PDFs already in `data/pdfs`; no download. Source: CVM ("Fonte: CVM").
"""

import itertools
import random
import statistics
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.ingest.pdf_download import storage_path
from dupla_entrada.rag.chunking import (
    Piece,
    article_numbers,
    by_article,
    by_paragraph,
    count_tokens,
    fixed_window,
)
from dupla_entrada.rag.extract import (
    MIN_USEFUL_CHARS_PER_PAGE,
    clean_pages,
    extract_pages,
    useful_chars,
)

SIZE, OVERLAP, MIN_ARTICLE = 500, 75, 50  # 15% overlap, inside RN-22's 400-600 / 10-15%
GROUPS = {"Estatuto Social": 10, "Fato Relevante": 5, "Comunicado ao Mercado": 5}
BINS = [0, 50, 100, 200, 300, 400, 500, 600, 10**9]
REPORT = Path("reports/chunking_experiment.md")

SQL = """SELECT sequence_no, category, sha256 FROM v_current_ipe_document
         WHERE category = %s AND download_status = 'ok' AND sha256 IS NOT NULL
           AND sequence_no IN (SELECT sequence_no FROM v_corpus_candidate)
         ORDER BY sequence_no"""


def pick_documents(
    conn: psycopg.Connection, seed: int = 20
) -> list[tuple[int, str, str]]:
    rnd = random.Random(seed)
    chosen = []
    for category, n in GROUPS.items():
        rows = conn.execute(SQL, (category,)).fetchall()
        chosen += [(a, b, c) for a, b, c in rnd.sample(rows, n)]
    return chosen


def load_text(sha: str) -> str:
    pages = clean_pages(
        extract_pages(storage_path(Path("data/pdfs"), sha), layout=True)
    )
    return "\n\n".join(p for p in pages if useful_chars(p) >= MIN_USEFUL_CHARS_PER_PAGE)


def histogram(sizes: list[int]) -> list[str]:
    lines = ["| tokens | chunks | |", "|---|---:|---|"]
    for lo, hi in itertools.pairwise(BINS):
        n = sum(lo <= s < hi for s in sizes)
        label = f"{lo}-{hi - 1}" if hi < 10**9 else f"{lo}+"
        lines.append(
            f"| {label} | {n} | {'#' * min(60, round(60 * n / max(1, len(sizes))))} |"
        )
    return lines


def summary(name: str, pieces_by_doc: dict[int, list[Piece]]) -> list[str]:
    sizes = [count_tokens(p.text) for ps in pieces_by_doc.values() for p in ps]
    if not sizes:
        return [f"### {name}", "", "No chunks.", ""]
    sizes_sorted = sorted(sizes)
    p95 = sizes_sorted[int(0.95 * (len(sizes) - 1))]
    tiny = sum(s < 50 for s in sizes)
    head = (
        f"{len(sizes)} chunks over {len(pieces_by_doc)} documents; per document "
        f"{statistics.mean(len(v) for v in pieces_by_doc.values()):.1f} on average; "
        f"tokens median {statistics.median(sizes):.0f}, p95 {p95}, max {max(sizes)}; "
        f"under 50 tokens: {tiny} ({100 * tiny / len(sizes):.0f}%)."
    )
    return [f"### {name}", "", head, "", *histogram(sizes), ""]


def main() -> None:
    with psycopg.connect(settings.database_url) as conn:
        docs = pick_documents(conn)
    texts = {seq: (cat, load_text(sha)) for seq, cat, sha in docs}
    strategies = {
        f"(a) fixed window {SIZE} tokens, overlap {OVERLAP}": lambda t: fixed_window(
            t, SIZE, OVERLAP
        ),
        f"(b) paragraphs, ceiling {SIZE}": lambda t: by_paragraph(t, SIZE),
        f"(c) by article, ceiling {SIZE}, overlap {OVERLAP}, articles under {MIN_ARTICLE} joined": lambda t: (
            by_article(t, SIZE, OVERLAP, MIN_ARTICLE)
        ),
    }
    lines = [
        "# Chunking experiment",
        "",
        "Fonte: CVM (ODbL). The same 20 current IPE documents (seed 20) for every strategy.",
        "Tokens are counted by a word-and-punctuation proxy, not the embedding model's tokenizer (F2-06).",
        "",
        "## Documents",
        "",
        "| category | documents | tokens median | tokens max |",
        "|---|---:|---:|---:|",
    ]
    for category in GROUPS:
        sizes = [count_tokens(t) for c, t in texts.values() if c == category]
        lines.append(
            f"| {category} | {len(sizes)} | {statistics.median(sizes):.0f} | {max(sizes)} |"
        )
    lines.append("")
    for name, fn in strategies.items():
        lines += [f"## {name}", ""]
        for label, wanted in (
            ("Bylaws (Estatuto Social)", {"Estatuto Social"}),
            ("Notices (Fato Relevante, Comunicado)", set(GROUPS) - {"Estatuto Social"}),
        ):
            by_doc = {seq: fn(t) for seq, (c, t) in texts.items() if c in wanted}
            lines += summary(label, by_doc)
    nums = {
        seq: article_numbers(t)
        for seq, (c, t) in texts.items()
        if c == "Estatuto Social"
    }
    lines += [
        "## Sanity of the article regex (bylaws)",
        "",
        "| document | articles found | out of order |",
        "|---:|---:|---:|",
    ]
    for seq, ns in nums.items():
        lines.append(
            f"| {seq} | {len(ns)} | {sum(b < a for a, b in itertools.pairwise(ns))} |"
        )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
