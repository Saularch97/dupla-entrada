"""BM25 against `ts_rank_cd` on the DEV retrieval questions and the exact-term queries.

    uv run python scripts/compare_bm25.py      # -> reports/bm25_comparison.md

Dev only: the frozen test split is not read. Calls Voyage (question vectors and reranker).
Source: CVM ("Fonte: CVM").
"""

import json
import re
import time
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.retrieval import ContentQuestion, first_rank, summarise
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import configure_session, hybrid_search_sql
from dupla_entrada.rag.lexical import bm25_stats, lexical_search
from dupla_entrada.rag.rerank import Reranker

REPORT = Path("reports/bm25_comparison.md")
LEXICAL = [("ts_rank any", "any"), ("ts_rank all", "all"), ("bm25", "bm25")]
HYBRID = [  # name, lexical modes, lexical weight
    ("previous: any + all, w 0.5", ("any", "all"), 0.5),
    ("bm25, w 0.5", ("bm25",), 0.5),
    ("bm25, w 1", ("bm25",), 1.0),
    ("bm25 + all, w 0.5", ("bm25", "all"), 0.5),
]


def main() -> None:
    read = lambda p: Path(p).read_text("utf-8")
    questions = [
        ContentQuestion(**json.loads(x))
        for x in read("golden/e6_content_dev.jsonl").splitlines()
    ]
    terms = json.loads(read("golden/lexical_vs_vector_queries.json"))["queries"]
    vectors = Embedder(VOYAGE_4).encode([q.query for q in questions], "query")
    reranker = Reranker()
    header = "| hit@1 | hit@5 | hit@20 | MRR | ms/question |"
    lines = [f"# BM25 against ts_rank_cd, dev ({len(questions)} content questions)", ""]

    def row(name, search, company):
        ranks, seconds = [], 0.0
        for q, vec in zip(questions, vectors, strict=True):
            filters = Filters(cvm_code=q.cvm_code) if company else None
            start = time.perf_counter()
            results = search(q.query, vec, filters)
            seconds += time.perf_counter() - start
            ranks.append(first_rank(results, q.is_passage))
        s = summarise(ranks)
        return (
            f"| {name} | {s['hit@1']:.1%} | {s['hit@5']:.1%} | {s['hit@20']:.1%} "
            f"| {s['mrr']:.3f} | {1000 * seconds / len(questions):.0f} |"
        )

    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)
        bm25_stats(conn)  # read once, outside the timings
        for company in (False, True):
            label = "company filter" if company else "no filter"
            lines += [
                f"## Lexical alone, {label}",
                "",
                f"| search {header}",
                "|---" * 6 + "|",
            ]
            for name, mode in LEXICAL:
                lines.append(
                    row(
                        name,
                        lambda q, v, f, m=mode: lexical_search(conn, q, f, 20, m),
                        company,
                    )
                )
            for rerank in (False, True):
                stage = "hybrid + rerank" if rerank else "hybrid"
                lines += [
                    "",
                    f"## {stage}, {label}",
                    "",
                    f"| lexical side {header}",
                    "|---" * 6 + "|",
                ]
                for name, modes, weight in HYBRID:

                    def search(q, v, f, modes=modes, weight=weight, rerank=rerank):
                        found = hybrid_search_sql(
                            conn, q, v, f, 20, modes=modes, lexical_weight=weight
                        )
                        if not rerank:
                            return found
                        return [r.result for r in reranker.rerank(q, found, 20)]

                    lines.append(row(name, search, company))
            lines.append("")

        lines += [
            f"## Exact terms ({len(terms)} queries): relevant chunks in the lexical top 5",
            "",
            "A regex proxy that favours exact terms by construction.",
            "",
            "| query | " + " | ".join(n for n, _ in LEXICAL) + " |",
            "|---" * (len(LEXICAL) + 1) + "|",
        ]
        totals = [0] * len(LEXICAL)
        for t in terms:
            pattern = re.compile(t["must_contain"], re.IGNORECASE)
            counts = [
                sum(
                    bool(pattern.search(h.text))
                    for h in lexical_search(conn, t["query"], None, 5, m)
                )
                for _, m in LEXICAL
            ]
            totals = [a + b for a, b in zip(totals, counts, strict=True)]
            lines.append(
                f"| {t['query']} | " + " | ".join(f"{c}/5" for c in counts) + " |"
            )
        lines.append(
            "| **total** | "
            + " | ".join(f"**{c}/{5 * len(terms)}**" for c in totals)
            + " |"
        )
    REPORT.write_text("\n".join(lines) + "\n\nFonte: CVM\n", "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
