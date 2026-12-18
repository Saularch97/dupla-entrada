"""Compare two embedding models on 20 pt-BR queries (card F2-06).

Run: `uv run python scripts/compare_embeddings.py` -> `reports/embedding_comparison.md` (calls the Voyage API).
Corpus: the 20 target documents + 580 random ones (seed 6), chunked with decision 27's routing.
Metric (document level): hit@1, hit@5, MRR over the 20 queries. In memory only: no database.
Source: CVM ("Fonte: CVM").
"""

import json
import random
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.corpus import CEILING, ipe_chunks_of, list_ipe_documents
from dupla_entrada.rag.embed import VOYAGE_4, VOYAGE_4_LARGE, Embedder, ModelSpec

QUERIES = Path("golden/embedding_queries.json")
REPORT = Path("reports/embedding_comparison.md")
EXTRA_DOCS = 580
# Local tokenizer used only to COUNT tokens when sizing chunks (no model is run).
TOKENIZER = "BAAI/bge-m3"


def evaluate(spec: ModelSpec, chunks, queries) -> dict:
    emb = Embedder(spec)
    t0 = time.time()
    vectors = emb.encode([c.text for c in chunks], "document")
    seconds = time.time() - t0
    qv = emb.encode([q["query"] for q in queries], "query")
    scores = qv @ vectors.T
    doc_of = [int(c.origin.split(":")[1]) for c in chunks]
    ranks = []
    for i, q in enumerate(queries):
        seen: list[int] = []
        for j in np.argsort(-scores[i]):
            if doc_of[j] not in seen:
                seen.append(doc_of[j])
            if q["sequence_no"] in seen:
                break
        ranks.append(seen.index(q["sequence_no"]) + 1)
    return {
        "model": spec.name,
        "dim": spec.dim,
        "seconds": seconds,
        "tokens": emb.total_tokens,
        "chunks_per_s": len(chunks) / seconds,
        "hit1": sum(r == 1 for r in ranks) / len(ranks),
        "hit5": sum(r <= 5 for r in ranks) / len(ranks),
        "mrr": sum(1 / r for r in ranks) / len(ranks),
        "ranks": ranks,
    }


def main() -> None:
    queries = json.loads(QUERIES.read_text(encoding="utf-8"))["queries"]
    with psycopg.connect(settings.database_url) as conn:
        docs = list_ipe_documents(conn)
    targets = {q["sequence_no"] for q in queries}
    rest = [d for d in docs if d.sequence_no not in targets]
    chosen = [d for d in docs if d.sequence_no in targets] + random.Random(6).sample(
        rest, EXTRA_DOCS
    )
    with ProcessPoolExecutor(6) as pool:
        chunks = [
            c
            for cs in pool.map(
                ipe_chunks_of, [(d, TOKENIZER) for d in chosen], chunksize=4
            )
            for c in cs
        ]
    print(f"{len(chosen)} documents, {len(chunks)} chunks")
    results = [evaluate(spec, chunks, queries) for spec in (VOYAGE_4, VOYAGE_4_LARGE)]
    lines = [
        "# Embedding model comparison (F2-06)",
        "",
        "Fonte: CVM (ODbL). 20 pt-BR dev queries (`golden/embedding_queries.json`), each with one",
        f"relevant document; corpus of {len(chosen)} documents, {len(chunks)} chunks (ceiling {CEILING} tokens).",
        "A hit means the relevant document is among the top results (best chunk per document).",
        "",
        "| model | dim | hit@1 | hit@5 | MRR | embed time | tokens billed |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r['model']} | {r['dim']} | {r['hit1']:.0%} | {r['hit5']:.0%} | {r['mrr']:.3f} | "
            f"{r['seconds']:.0f} s | {r['tokens']:,} |"
        )
    lines += ["", "Rank of the relevant document per query (1 = first):", ""]
    lines += [
        "| query | " + " | ".join(r["model"] for r in results) + " |",
        "|---|" + "---:|" * len(results),
    ]
    for i, q in enumerate(queries):
        lines.append(
            f"| {q['query'][:70]} | "
            + " | ".join(str(r["ranks"][i]) for r in results)
            + " |"
        )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
