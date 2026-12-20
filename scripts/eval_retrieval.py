"""E6 retrieval eval on the production index (card F2-10).

    uv run python scripts/eval_retrieval.py            # dev: run as often as you like
    uv run python scripts/eval_retrieval.py --test     # test: ONCE, after choosing on dev

Writes `reports/e6_<split>.md`. The test run refuses to start if the frozen files changed or if
its report already exists (never tune while looking at test). Calls Voyage for the question
vectors and the reranker. Source: CVM ("Fonte: CVM").
"""

import argparse
import hashlib
import json
import statistics
import time
from datetime import date
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.retrieval import (
    SYSTEMS,
    ContentQuestion,
    content_ranks,
    first_rank,
    precision_at,
    run_system,
    summarise,
)
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import configure_session
from dupla_entrada.rag.rerank import Reranker

GOLDEN = Path("golden")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def check_frozen(name: str) -> None:
    expected = (GOLDEN / f"{name}.sha256").read_text().split()[0]
    actual = hashlib.sha256((GOLDEN / f"{name}.jsonl").read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(f"{name} changed since it was frozen")


def metadata_eval(conn, reranker, embedder, questions: list[dict]) -> list[str]:
    vectors = embedder.encode([q["query"] for q in questions], "query")
    configs = {
        "hybrid, no filter": ("hybrid", False),
        "hybrid, filtered": ("hybrid", True),
        "hybrid + rerank, filtered": ("rerank", True),
    }
    rows = []
    for label, (system, use_filter) in configs.items():
        hits, precisions = [], []
        for q, vec in zip(questions, vectors, strict=True):
            relevant = set(q["relevant"])
            filters = (
                Filters(
                    cvm_code=q["cvm_code"],
                    category=q["category"],
                    delivered_from=date.fromisoformat(q["delivered_from"]),
                    delivered_to=date.fromisoformat(q["delivered_to"]),
                )
                if use_filter
                else None
            )
            results = run_system(system, conn, reranker, q["query"], vec, filters)
            is_rel = lambda r, rel=relevant: r.origin in rel
            hits.append(first_rank(results, is_rel))
            precisions.append(precision_at(results, is_rel, 5))
        hit5 = sum(r is not None and r <= 5 for r in hits) / len(hits)
        rows.append(f"| {label} | {hit5:.1%} | {statistics.mean(precisions):.1%} |")
    return [
        f"## Metadata questions ({len(questions)})",
        "",
        "Target (initial): hit@5 >= 90% with the filter. Relevant = a chunk of any catalog",
        "document of that company, category and month; precision@5 = share of the top 5 that is.",
        "",
        "| system | hit@5 | precision@5 |",
        "|---|---|---|",
        *rows,
    ]


def content_eval(
    conn, reranker, embedder, questions: list[ContentQuestion]
) -> list[str]:
    vectors = embedder.encode([q.query for q in questions], "query")
    lines = [
        f"## Content questions ({len(questions)}, {len({q.sequence_no for q in questions})} documents)",
        "",
        (
            "Passage = right document and a chunk that matches the answer pattern. "
            "Document = any chunk of the right document. Answer (lenient) = any chunk of the same company "
            "that contains the answer, even from a sibling document (e.g. an older bylaws version)."
        ),
        "",
        "| system | company filter | passage hit@1 | passage hit@5 | passage hit@20 | MRR | document hit@5 | answer hit@5 | ms/question |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for use_filter in (False, True):
        for system in SYSTEMS:
            start = time.perf_counter()
            passage = content_ranks(
                questions, vectors, system, conn, reranker, use_filter
            )
            ms = (time.perf_counter() - start) * 1000 / len(questions)
            doc = content_ranks(
                questions, vectors, system, conn, reranker, use_filter, "document"
            )
            ans = content_ranks(
                questions, vectors, system, conn, reranker, use_filter, "answer"
            )
            s, d, a = summarise(passage), summarise(doc), summarise(ans)
            lines.append(
                f"| {system} | {'yes' if use_filter else 'no'} | {s['hit@1']:.1%} | {s['hit@5']:.1%} "
                f"| {s['hit@20']:.1%} | {s['mrr']:.3f} | {d['hit@5']:.1%} | {a['hit@5']:.1%} | {ms:.0f} |"
            )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    split = "test" if parser.parse_args().test else "dev"
    report = Path(f"reports/e6_{split}.md")
    if split == "test":
        check_frozen("e6_content_test")
        check_frozen("e6_metadata_test")
        if report.exists():
            raise SystemExit(f"{report} exists: the test split is reported once")
    metadata = read_jsonl(GOLDEN / f"e6_metadata_{split}.jsonl")
    content = [
        ContentQuestion(**{k: v for k, v in q.items()})
        for q in read_jsonl(GOLDEN / f"e6_content_{split}.jsonl")
    ]
    embedder, reranker = Embedder(VOYAGE_4), Reranker()
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)
        lines = [f"# E6 retrieval eval, {split} (F2-10)", ""]
        lines += metadata_eval(conn, reranker, embedder, metadata) + [""]
        lines += content_eval(conn, reranker, embedder, content)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
