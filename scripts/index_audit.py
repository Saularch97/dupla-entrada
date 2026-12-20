"""Load the audit reports into `audit_report` and `chunk` (card F2-11). Idempotent.

Run: `uv run python scripts/index_audit.py [--dry-run]`. `--dry-run` loads the SQL rows, builds the
chunks and prints how many tokens would be embedded, without calling Voyage.
Source: CVM ("Fonte: CVM").
"""

import argparse
from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.rag.audit_data import load_vocabulary
from dupla_entrada.rag.audit_load import audit_chunks, load_rows, read_rows
from dupla_entrada.rag.corpus import tokenizer_for
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.index import index_chunks

ZIP = Path("data/downloads/dfp_cia_aberta_2025.zip")
VOCAB = Path("data/vocab_pt.json")
TOKENIZER = "BAAI/bge-m3"


def main() -> None:
    dry = argparse.ArgumentParser()
    dry.add_argument("--dry-run", action="store_true")
    dry_run = dry.parse_args().dry_run
    with psycopg.connect(settings.database_url) as conn:
        loaded, unmapped = load_rows(conn, read_rows(ZIP))
        print(f"audit_report: {loaded} rows loaded, {unmapped} unmapped")
        chunks = audit_chunks(
            conn, ZIP, load_vocabulary(VOCAB), tokenizer_for(TOKENIZER)
        )
        tokens = sum(c.tokens for c in chunks)
        print(
            f"{len(chunks)} chunks, {tokens:,} tokens (proxy count), {len({c.origin for c in chunks})} reports"
        )
        if dry_run:
            return
        embedder = Embedder(VOYAGE_4)
        embedded, skipped = index_chunks(conn, chunks, embedder, VOYAGE_4.name)
        print(
            f"embedded {embedded}, skipped {skipped}, billed {embedder.total_tokens:,} tokens"
        )
        conn.execute("SELECT refresh_lexeme_stat()")
        conn.commit()


if __name__ == "__main__":
    main()
