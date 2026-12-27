"""Chunk the whole IPE corpus, embed it with Voyage and store it in `chunk` (card F2-06).

Run: `uv run python scripts/index_chunks.py [--limit N]`. Idempotent and resumable: chunks already
stored with the same text and model are skipped (no API call), and every batch is committed.
Source: CVM ("Fonte: CVM").
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.corpus import ipe_chunks_of, list_ipe_documents
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.index import index_chunks

TOKENIZER = "BAAI/bge-m3"  # local tokenizer, only to count tokens when sizing chunks
GROUP = 200  # documents chunked, then embedded and committed together
WORKERS = 6  # 16 workers ran out of memory on this 11 GB machine


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limit", type=int, default=None, help="only the first N documents"
    )
    limit = parser.parse_args().limit

    embedder = Embedder(VOYAGE_4)
    with psycopg.connect(settings.database_url) as conn:
        docs = list_ipe_documents(conn)[:limit]
        print(f"{len(docs)} documents to chunk")
        start = time.time()
        total_embedded = total_skipped = 0
        with ProcessPoolExecutor(WORKERS) as pool:
            for i in range(0, len(docs), GROUP):
                jobs = [(d, TOKENIZER) for d in docs[i : i + GROUP]]
                chunks = [
                    c for cs in pool.map(ipe_chunks_of, jobs, chunksize=4) for c in cs
                ]
                embedded, skipped = index_chunks(conn, chunks, embedder, VOYAGE_4.name)
                total_embedded += embedded
                total_skipped += skipped
                print(
                    f"docs {min(i + GROUP, len(docs))}/{len(docs)}: embedded {embedded}, "
                    f"skipped {skipped}, billed {embedder.total_tokens:,} tokens, "
                    f"{time.time() - start:.0f} s",
                    flush=True,
                )
        conn.execute("SELECT refresh_lexeme_stat()")  # BM25 reads word frequencies
        conn.commit()
    print(f"done: embedded {total_embedded}, skipped {total_skipped}")


if __name__ == "__main__":
    main()
