"""Build `data/vocab_pt.json`: word frequencies from the IPE PDFs already downloaded (card F2-04).

Run: `uv run python scripts/build_vocab.py`. No download: reads `data/pdfs`.
"""

from pathlib import Path

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.ingest.pdf_download import storage_path
from dupla_entrada.rag.audit_data import build_vocabulary, save_vocabulary

SQL = """SELECT DISTINCT sha256 FROM ipe_document
         WHERE download_status = 'ok' AND sha256 IS NOT NULL
           AND sequence_no IN (SELECT sequence_no FROM v_corpus_candidate)"""

if __name__ == "__main__":
    with psycopg.connect(settings.database_url) as conn:
        pdfs = [
            storage_path(Path("data/pdfs"), sha)
            for (sha,) in conn.execute(SQL).fetchall()
        ]
    vocab = build_vocabulary(pdfs)
    save_vocabulary(vocab, Path("data/vocab_pt.json"))
    print(f"{len(vocab.counts):,} words, {vocab.total:,} tokens")
