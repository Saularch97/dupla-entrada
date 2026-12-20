"""Tune the lexical side of hybrid search on the DEV content questions (card F2-10).

Run: `uv run python scripts/tune_lexical.py` -> `reports/e6_tune_lexical.md`. Dev only: the test
split is not read here. No reranker (so no extra cost): hit@20 is what the reranker can use.
Source: CVM ("Fonte: CVM").
"""

import json
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.evals.retrieval import ContentQuestion, first_rank, summarise
from dupla_entrada.rag import lexical
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import configure_session, hybrid_search_sql
from dupla_entrada.rag.lexical import lexical_search

REPORT = Path("reports/e6_tune_lexical.md")
DEPTH = 20
MAX_DF = (0.002, 0.005, 0.01, 0.02, 0.05)
MODES = [("any", "all"), ("rare",), ("rare", "all"), ("any",), ("all",)]


def evaluate(conn, questions, vectors, company_filter, search):
    ranks = []
    for q, vec in zip(questions, vectors, strict=True):
        filters = Filters(cvm_code=q.cvm_code) if company_filter else None
        ranks.append(first_rank(search(q, vec, filters), q.is_passage))
    s = summarise(ranks)
    return f"{s['hit@5']:.1%} | {s['hit@20']:.1%} | {s['mrr']:.3f}"


def main() -> None:
    path = Path("golden/e6_content_dev.jsonl")
    questions = [
        ContentQuestion(**json.loads(x)) for x in path.read_text("utf-8").splitlines()
    ]
    vectors = Embedder(VOYAGE_4).encode([q.query for q in questions], "query")
    lines = [
        "# E6 lexical tuning on dev (F2-10)",
        "",
        f"{len(questions)} dev content questions, passage-level, no reranker.",
        "",
        "## Lexical alone",
        "",
        "| mode | max df | no filter hit@5 / hit@20 / MRR | company filter hit@5 / hit@20 / MRR |",
        "|---|---|---|---|",
    ]
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)

        def lex(mode):
            def search(q, vec, filters):
                hits = lexical_search(conn, q.query, filters, DEPTH, mode)
                return [lexical_result(h) for h in hits]

            return search

        for mode, df in [("any", None), *[("rare", d) for d in MAX_DF]]:
            if df:
                lexical.RARE_MAX_DF = df
            row = [
                evaluate(conn, questions, vectors, f, lex(mode)) for f in (False, True)
            ]
            lines.append(f"| {mode} | {df or '-'} | {row[0]} | {row[1]} |")
        lines += [
            "",
            "## Hybrid (vector + the lexical modes listed)",
            "",
            "| lexical modes | max df | no filter hit@5 / hit@20 / MRR | company filter hit@5 / hit@20 / MRR |",
            "|---|---|---|---|",
        ]
        for modes in MODES:
            for df in MAX_DF if "rare" in modes else (None,):
                if df:
                    lexical.RARE_MAX_DF = df

                def hyb(q, vec, filters, modes=modes):
                    return hybrid_search_sql(
                        conn, q.query, vec, filters, DEPTH, modes=modes
                    )

                row = [
                    evaluate(conn, questions, vectors, f, hyb) for f in (False, True)
                ]
                lines.append(
                    f"| {'+'.join(modes)} | {df or '-'} | {row[0]} | {row[1]} |"
                )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def lexical_result(h):
    from dupla_entrada.rag.hybrid import Result

    return Result(h.chunk_id, h.score, h.origin, h.ref, h.text, h.metadata)


if __name__ == "__main__":
    main()
