"""Reranker experiment (card F2-09).

Run: `uv run python scripts/rerank_experiment.py` -> `reports/rerank.md`.
30 cases: the 20 labelled queries of `golden/embedding_queries.json` (relevant = a chunk of the
labelled IPE document) and the 10 of `golden/lexical_vs_vector_queries.json` (relevant = text
matches the regex, a rough proxy). Hybrid top-20, then rerank to the top 5; compares the rank of
the first relevant chunk before and after. Also p50/p95 latency of one rerank call (20 pairs)
and what the same model would cost over the whole corpus (extrapolation, not measured).
Calls Voyage for 30 query vectors and 30 rerank calls. Source: CVM ("Fonte: CVM").
"""

import json
import re
import statistics
import time
from collections.abc import Callable
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.hybrid import Result, configure_session, hybrid_search_sql
from dupla_entrada.rag.rerank import MODEL, Reranker

CANDIDATES = 20
TOP = 5
REPORT = Path("reports/rerank.md")
CORPUS_CHUNKS = 74_711  # decision 28


def first_relevant(
    results: list[Result], is_relevant: Callable[[Result], bool]
) -> int | None:
    for i, r in enumerate(results, start=1):
        if is_relevant(r):
            return i
    return None


def verdict(before: int | None, after: int | None) -> str:
    if before == after:
        return "same"
    if after is None:
        return "worse"
    if before is None or after < before:
        return "better"
    return "worse"


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def load_cases() -> list[tuple[str, Callable[[Result], bool]]]:
    labelled = json.loads(Path("golden/embedding_queries.json").read_text("utf-8"))
    proxy = json.loads(Path("golden/lexical_vs_vector_queries.json").read_text("utf-8"))
    cases = []
    for q in labelled["queries"]:
        origin = f"ipe:{q['sequence_no']}"
        cases.append((q["query"], lambda r, o=origin: r.origin == o))
    for q in proxy["queries"]:
        pattern = re.compile(q["must_contain"], re.IGNORECASE)
        cases.append((q["query"], lambda r, p=pattern: bool(p.search(r.text))))
    return cases


def main() -> None:
    cases = load_cases()
    vectors = Embedder(VOYAGE_4).encode([q for q, _ in cases], "query")
    reranker = Reranker()
    rows, latencies = [], []
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)
        for (query, relevant), vec in zip(cases, vectors, strict=True):
            hybrid = hybrid_search_sql(conn, query, vec, None, CANDIDATES)
            start = time.perf_counter()
            reranked = reranker.rerank(query, hybrid, CANDIDATES)
            latencies.append((time.perf_counter() - start) * 1000)
            after_order = [x.result for x in reranked]
            before = first_relevant(hybrid, relevant)
            after = first_relevant(after_order, relevant)
            rows.append((query, before, after, verdict(before, after)))
    counts = {v: sum(r[3] == v for r in rows) for v in ("better", "same", "worse")}
    hit5 = lambda idx: sum(r[idx] is not None and r[idx] <= TOP for r in rows)
    per_pair = statistics.mean(latencies) / CANDIDATES
    tokens_per_pair = reranker.total_tokens / (len(rows) * CANDIDATES)
    fmt = lambda x: "-" if x is None else str(x)
    lines = [
        "# Reranker experiment (F2-09)",
        "",
        f"Model `{MODEL}` (hosted). {len(rows)} cases, hybrid top-{CANDIDATES} then rerank.",
        "",
        (
            f"Rank of the first relevant chunk: better {counts['better']}, same {counts['same']}, "
            f"worse {counts['worse']}. Relevant chunk in the top {TOP}: "
            f"hybrid {hit5(1)}/{len(rows)}, reranked {hit5(2)}/{len(rows)}."
        ),
        "",
        "| query | rank before | rank after | verdict |",
        "|---|---|---|---|",
        *[f"| {q} | {fmt(b)} | {fmt(a)} | {v} |" for q, b, a, v in rows],
        "",
        f"## Latency (one call, {CANDIDATES} pairs, includes the network)",
        "",
        (
            f"p50 {percentile(latencies, 0.5):.0f} ms, p95 {percentile(latencies, 0.95):.0f} ms, "
            f"max {max(latencies):.0f} ms. Tokens billed: {reranker.total_tokens}."
        ),
        "",
        "## Why not use it for the first search",
        "",
        (
            f"A cross-encoder needs one pass per (query, chunk) pair. Measured: "
            f"{per_pair:.0f} ms per pair at 20 pairs per call (the call is dominated by the "
            f"network, so this is an upper bound per pair). Over the {CORPUS_CHUNKS:,} chunks "
            f"that is {CORPUS_CHUNKS} pairs per question: about {per_pair * CORPUS_CHUNKS / 60000:.0f} "
            "minutes at the same rate (extrapolation, not measured). "
            f"Tokens: {tokens_per_pair:.0f} per pair, so one question over the whole corpus "
            f"would read about {tokens_per_pair * CORPUS_CHUNKS / 1e6:.0f}M tokens "
            "(extrapolation). The HNSW index answers in "
            "1-3 ms (decision 29) because the bi-encoder vectors of the chunks are computed once, "
            "ahead of time."
        ),
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:44]))


if __name__ == "__main__":
    main()
