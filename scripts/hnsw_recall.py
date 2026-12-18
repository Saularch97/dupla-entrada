"""HNSW recall against exact search, plus EXPLAIN ANALYZE (card F2-06).

Run: `uv run python scripts/hnsw_recall.py` -> `reports/hnsw_recall.md`.
50 pt-BR queries (20 embedding queries + 30 extra). For each: top-K by exact scan (index
disabled) vs top-K through the HNSW index; recall@K = |exact ∩ hnsw| / K. Sweeps `ef_search`.
Calls the Voyage API once for the 50 query vectors. Source: CVM ("Fonte: CVM").
"""

import json
import re
import statistics
import time
from pathlib import Path

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from dupla_entrada.config import settings
from dupla_entrada.rag.embed import VOYAGE_4, Embedder

K = 10
EF_SEARCH_VALUES = (10, 20, 40, 100, 200)  # 40 is the pgvector default
REPORT = Path("reports/hnsw_recall.md")
SEARCH = "SELECT chunk_id FROM chunk WHERE embedding IS NOT NULL ORDER BY embedding <=> %s LIMIT %s"


def load_queries() -> list[str]:
    main = json.loads(Path("golden/embedding_queries.json").read_text(encoding="utf-8"))
    extra = json.loads(
        Path("golden/recall_extra_queries.json").read_text(encoding="utf-8")
    )
    return [q["query"] for q in main["queries"]] + extra["queries"]


def top_k(
    conn: psycopg.Connection, vector: np.ndarray, index: bool
) -> tuple[list[str], float]:
    """Returns (chunk ids, milliseconds). `index=False` forces a sequential scan (exact)."""
    flag = "on" if index else "off"
    conn.execute(f"SET enable_indexscan = {flag}")
    start = time.perf_counter()
    rows = conn.execute(SEARCH, (vector, K)).fetchall()
    return [r[0] for r in rows], (time.perf_counter() - start) * 1000


def main() -> None:
    queries = load_queries()
    vectors = Embedder(VOYAGE_4).encode(queries, "query")
    with psycopg.connect(settings.database_url) as conn:
        register_vector(conn)
        (n_chunks,) = conn.execute(
            "SELECT count(*) FROM chunk WHERE embedding IS NOT NULL"
        ).fetchone()
        exact = [top_k(conn, v, index=False) for v in vectors]
        exact_ms = statistics.mean(ms for _, ms in exact)
        lines = [
            "# HNSW recall vs exact search (F2-06)",
            "",
            (
                f"Fonte: CVM (ODbL). {len(queries)} pt-BR queries, {n_chunks} chunks, "
                f"`voyage-4` (1024 dim), index `hnsw (m=16, ef_construction=64)`, top-{K}."
            ),
            "",
            "| ef_search | mean recall@10 | min recall@10 | mean ms/query |",
            "|---:|---:|---:|---:|",
            f"| exact scan | 1.000 | 1.000 | {exact_ms:.1f} |",
        ]
        for ef in EF_SEARCH_VALUES:
            conn.execute(f"SET hnsw.ef_search = {ef}")
            recalls, times = [], []
            for v, (truth, _) in zip(vectors, exact, strict=True):
                found, ms = top_k(conn, v, index=True)
                recalls.append(len(set(found) & set(truth)) / K)
                times.append(ms)
            lines.append(
                f"| {ef} | {statistics.mean(recalls):.3f} | {min(recalls):.2f} | "
                f"{statistics.mean(times):.1f} |"
            )
        conn.execute("SET enable_indexscan = on")
        conn.execute("SET hnsw.ef_search = 40")
        plan = conn.execute(
            f"EXPLAIN (ANALYZE, BUFFERS) {SEARCH}", (vectors[0], K)
        ).fetchall()
    lines += ["", "EXPLAIN ANALYZE of the first query (ef_search = 40):", "", "```"]
    lines += [
        re.sub(r"'\[[^\]]*\]'::vector", "'[...]'::vector", row[0]) for row in plan
    ]
    lines += ["```", ""]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
