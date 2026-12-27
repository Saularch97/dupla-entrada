"""Tune the weight of the lexical ranking in RRF on the DEV content questions (card F2-10).

Run: `uv run python scripts/tune_fusion.py` -> `reports/e6_tune_fusion.md`. Dev only. Also counts
relevant chunks in the top 5 of the 10 short exact-term queries of F2-07, so a weight that helps
long questions cannot silently hurt names, acronyms and law numbers. Source: CVM ("Fonte: CVM").
"""

import json
import re
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.retrieval import (
    ContentQuestion,
    content_ranks,
    run_system,
    summarise,
)
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.hybrid import LEXICAL_MODES, configure_session
from dupla_entrada.rag.rerank import Reranker

REPORT = Path("reports/e6_tune_fusion.md")
WEIGHTS = (1.0, 0.5, 0.25, 0.1)


def exact_term_hits(conn, reranker, system, weight, queries, vectors) -> int:
    total = 0
    for q, vec in zip(queries, vectors, strict=True):
        pattern = re.compile(q["must_contain"], re.IGNORECASE)
        results = run_system(system, conn, reranker, q["query"], vec, None, 20, weight)[
            :5
        ]
        total += sum(bool(pattern.search(r.text)) for r in results)
    return total


def main() -> None:
    dev = [
        ContentQuestion(**json.loads(x))
        for x in Path("golden/e6_content_dev.jsonl").read_text("utf-8").splitlines()
    ]
    exact = json.loads(
        Path("golden/lexical_vs_vector_queries.json").read_text("utf-8")
    )["queries"]
    embedder, reranker = Embedder(VOYAGE_4), Reranker()
    vectors = embedder.encode([q.query for q in dev], "query")
    exact_vectors = embedder.encode([q["query"] for q in exact], "query")
    lines = [
        "# E6 fusion weight tuning on dev (F2-10)",
        "",
        (
            f"{len(dev)} dev content questions (passage-level), production index. "
            "`exact` = relevant chunks in the top 5 of the 10 short exact-term queries (max 50). "
            f"Lexical modes: {LEXICAL_MODES}. Weight = weight of the lexical ranking, vector = 1."
        ),
        "",
        "| system | lexical weight | filter | hit@1 | hit@5 | hit@20 | MRR | exact |",
        "|---|---|---|---|---|---|---|---|",
    ]
    rows = [("vector", None), ("vector_rerank", None)]
    rows += [(system, w) for system in ("hybrid", "rerank") for w in WEIGHTS]
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)
        for system, weight in rows:
            exact_hits = exact_term_hits(
                conn, reranker, system, weight, exact, exact_vectors
            )
            for use_filter in (False, True):
                ranks = content_ranks(
                    dev, vectors, system, conn, reranker, use_filter, True, weight
                )
                s = summarise(ranks)
                lines.append(
                    f"| {system} | {weight if weight is not None else '-'} | {'yes' if use_filter else 'no'} "
                    f"| {s['hit@1']:.1%} | {s['hit@5']:.1%} | {s['hit@20']:.1%} | {s['mrr']:.3f} | {exact_hits} |"
                )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
