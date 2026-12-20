"""Lexical vs vector search on queries chosen to make them diverge (card F2-07).

Run: `uv run python scripts/lexical_vs_vector.py` -> `reports/lexical_vs_vector.md`.
For each query: top-5 by lexical search and by vector search; a hit counts as relevant when
its text matches the query's `must_contain` regex (a rough proxy, see the queries file).
Calls the Voyage API once for the 10 query vectors. Source: CVM ("Fonte: CVM").
"""

import json
import re
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

from dupla_entrada.config import settings
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.lexical import lexical_search

K = 5
REPORT = Path("reports/lexical_vs_vector.md")
VECTOR_SQL = """SELECT chunk_id, text FROM chunk WHERE embedding IS NOT NULL
                ORDER BY embedding <=> %s LIMIT %s"""


def winner(lexical: int, vector: int) -> str:
    """Who put more relevant chunks in the top-K."""
    if lexical == vector:
        return "tie"
    return "lexical" if lexical > vector else "vector"


def snippet(text: str, pattern: re.Pattern[str]) -> str:
    match = pattern.search(text)
    start = max(0, (match.start() if match else 0) - 40)
    return " ".join(text[start : start + 110].split())


def main() -> None:
    data = json.loads(
        Path("golden/lexical_vs_vector_queries.json").read_text(encoding="utf-8")
    )
    queries = data["queries"]
    vectors = Embedder(VOYAGE_4).encode([q["query"] for q in queries], "query")
    rows = []
    detail = []
    with psycopg.connect(settings.database_url) as conn:
        register_vector(conn)
        conn.execute("SET hnsw.ef_search = 200")
        for q, vec in zip(queries, vectors, strict=True):
            pattern = re.compile(q["must_contain"], re.IGNORECASE)
            lex = [h.text for h in lexical_search(conn, q["query"], k=K, match="any")]
            lex_all = [
                h.text for h in lexical_search(conn, q["query"], k=K, match="all")
            ]
            vec_texts = [t for _, t in conn.execute(VECTOR_SQL, (vec, K)).fetchall()]
            n_lex = sum(bool(pattern.search(t)) for t in lex)
            n_all = sum(bool(pattern.search(t)) for t in lex_all)
            n_vec = sum(bool(pattern.search(t)) for t in vec_texts)
            rows.append(
                (q["kind"], q["query"], n_lex, n_all, n_vec, winner(n_lex, n_vec))
            )
            detail.append((q["query"], lex[:2], vec_texts[:2], pattern))
    lines = [
        "# Lexical vs vector (F2-07)",
        "",
        f"Relevant chunks in the top-{K} (text matches the query's `must_contain` regex).",
        "",
        "| kind | query | lexical any | lexical all | vector | winner (any vs vector) |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {k} | {q} | {a}/{K} | {n}/{K} | {b}/{K} | {w} |"
        for k, q, a, n, b, w in rows
    ]
    totals = [r[5] for r in rows]
    sum_any, sum_all, sum_vec = (sum(r[i] for r in rows) for i in (2, 3, 4))
    lines += [
        "",
        (
            f"Lexical wins {totals.count('lexical')}, vector wins "
            f"{totals.count('vector')}, ties {totals.count('tie')}."
        ),
        "",
        (
            f"Relevant chunks summed over the queries (max {K * len(rows)}): "
            f"lexical any {sum_any}, lexical all {sum_all}, vector {sum_vec}."
        ),
        "",
        "## Top-2 of each (first characters around the match)",
    ]
    for query, lex, vec_texts, pattern in detail:
        lines += ["", f"**{query}**"]
        lines += [f"- lexical: {snippet(t, pattern)}" for t in lex]
        lines += [f"- vector: {snippet(t, pattern)}" for t in vec_texts]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:20]))


if __name__ == "__main__":
    main()
