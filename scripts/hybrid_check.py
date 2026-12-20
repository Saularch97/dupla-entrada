"""Hybrid search checks on 20 queries (card F2-08).

Run: `uv run python scripts/hybrid_check.py` -> `reports/hybrid_search.md`.
1. Python RRF and the one-query SQL version give the same result (ids and scores), with and
   without a company filter. Latency of each.
2. A selective filter (one company, about 1-2% of the chunks): how many vector results come
   back with `hnsw.iterative_scan` off and on.
Calls the Voyage API once for the 20 query vectors. Source: CVM ("Fonte: CVM").
"""

import json
import statistics
import time
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import (
    configure_session,
    hybrid_search,
    hybrid_search_sql,
    vector_search,
)

K = 10
REPORT = Path("reports/hybrid_search.md")


def timed(fn, *args):
    start = time.perf_counter()
    value = fn(*args)
    return value, (time.perf_counter() - start) * 1000


def same(a, b) -> bool:
    return [(r.chunk_id, r.score) for r in a] == [(r.chunk_id, r.score) for r in b]


def main() -> None:
    data = json.loads(Path("golden/embedding_queries.json").read_text(encoding="utf-8"))
    queries = data["queries"]
    vectors = Embedder(VOYAGE_4).encode([q["query"] for q in queries], "query")
    equal = {"no filter": 0, "company filter": 0}
    ms: dict[str, list[float]] = {"python": [], "sql": []}
    iterative: dict[str, list[int]] = {"off": [], "on": []}
    with psycopg.connect(settings.database_url) as conn:
        configure_session(conn)
        companies = [
            conn.execute(
                "SELECT (metadata->>'cvm_code')::int FROM chunk WHERE origin = %s LIMIT 1",
                (f"ipe:{q['sequence_no']}",),
            ).fetchone()[0]
            for q in queries
        ]
        for i, (q, vec) in enumerate(zip(queries, vectors, strict=True)):
            text = q["query"]
            for label, filters in (
                ("no filter", None),
                ("company filter", Filters(cvm_code=companies[i])),
            ):
                py, t_py = timed(hybrid_search, conn, text, vec, filters, K)
                sql, t_sql = timed(hybrid_search_sql, conn, text, vec, filters, K)
                equal[label] += same(py, sql)
                ms["python"].append(t_py)
                ms["sql"].append(t_sql)
            # selective filter: a company the query does NOT talk about (the next query's)
            other = Filters(cvm_code=companies[(i + 1) % len(queries)])
            for mode, flag in (("off", False), ("on", True)):
                configure_session(conn, iterative=flag)
                iterative[mode].append(len(vector_search(conn, vec, other, K)))
            configure_session(conn)
    n = len(queries)
    lines = [
        "# Hybrid search checks (F2-08)",
        "",
        f"## Python RRF vs one SQL query ({n} queries, top-{K}, same ids and scores)",
        "",
        "| case | identical |",
        "|---|---|",
        *[f"| {label} | {hits}/{n} |" for label, hits in equal.items()],
        "",
        "| implementation | mean ms | median ms | max ms |",
        "|---|---|---|---|",
        *[
            f"| {name} | {statistics.mean(v):.0f} | {statistics.median(v):.0f} | {max(v):.0f} |"
            for name, v in ms.items()
        ],
        "",
        "## Selective filter: a company the query is not about, vector search for top-10",
        "",
        "| `hnsw.iterative_scan` | mean rows returned | queries with fewer than 10 |",
        "|---|---|---|",
        *[
            f"| {mode} | {statistics.mean(v):.1f} | {sum(x < K for x in v)}/{n} |"
            for mode, v in iterative.items()
        ],
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
