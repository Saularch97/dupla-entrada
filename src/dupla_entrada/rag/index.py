"""Store chunks and their embeddings in Postgres (card F2-06).

Idempotent: a chunk whose id, text hash and embedding model are already stored is skipped, so
running twice embeds nothing the second time. Each batch is committed on its own: that commit is
the checkpoint, and a crash loses at most one batch.

Pure decision in `needs_embedding`; the rest is I/O. Source of the data: CVM ("Fonte: CVM").
"""

import hashlib
import json
from dataclasses import asdict
from datetime import date
from typing import Protocol

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from dupla_entrada.rag.chunking import Chunk, normalize

# chunk_id -> (text_hash, embedding_model) of what is already stored
Stored = dict[str, tuple[str, str | None]]


class Encoder(Protocol):
    def encode(self, texts: list[str], kind: str) -> np.ndarray: ...


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def needs_embedding(chunk: Chunk, stored: Stored, model: str) -> bool:
    """True when the chunk is new, its text changed, or it was embedded with another model."""
    row = stored.get(chunk.chunk_id)
    return row is None or row != (text_hash(chunk.text), model)


def metadata_json(chunk: Chunk) -> str:
    def default(value: object) -> str:
        if isinstance(value, date):
            return value.isoformat()
        raise TypeError(f"cannot serialise {type(value)}")

    meta = asdict(chunk.meta) if chunk.meta else {}
    return json.dumps(meta, default=default, ensure_ascii=False)


def stored_state(conn: psycopg.Connection, chunk_ids: list[str]) -> Stored:
    rows = conn.execute(
        "SELECT chunk_id, text_hash, embedding_model FROM chunk WHERE chunk_id = ANY(%s)",
        (chunk_ids,),
    ).fetchall()
    return {cid: (h, m) for cid, h, m in rows}


UPSERT_SQL = """
INSERT INTO chunk (chunk_id, origin, ref, position, text, text_hash, tokens, metadata,
                   embedding, embedding_model, embedded_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, now())
ON CONFLICT (chunk_id) DO UPDATE SET
    text = EXCLUDED.text, text_hash = EXCLUDED.text_hash, tokens = EXCLUDED.tokens,
    metadata = EXCLUDED.metadata, embedding = EXCLUDED.embedding,
    embedding_model = EXCLUDED.embedding_model, embedded_at = now()"""


def upsert_batch(
    conn: psycopg.Connection, chunks: list[Chunk], vectors: np.ndarray, model: str
) -> None:
    rows = [
        (
            c.chunk_id,
            c.origin,
            c.ref,
            c.position,
            c.text,
            text_hash(c.text),
            c.tokens,
            metadata_json(c),
            vectors[i],
            model,
        )
        for i, c in enumerate(chunks)
    ]
    with conn.cursor() as cur:
        cur.executemany(UPSERT_SQL, rows)


def index_chunks(
    conn: psycopg.Connection,
    chunks: list[Chunk],
    encoder: Encoder,
    model: str,
    batch_size: int = 256,
) -> tuple[int, int]:
    """Embed and store what is missing. Returns (embedded, skipped)."""
    register_vector(conn)
    stored = stored_state(conn, [c.chunk_id for c in chunks])
    todo = [c for c in chunks if needs_embedding(c, stored, model)]
    for i in range(0, len(todo), batch_size):
        batch = todo[i : i + batch_size]
        vectors = encoder.encode([c.text for c in batch], "document")
        upsert_batch(conn, batch, vectors, model)
        conn.commit()  # checkpoint
    return len(todo), len(chunks) - len(todo)
