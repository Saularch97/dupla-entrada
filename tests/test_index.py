"""Tests for rag/index.py and sql/010_chunk.sql (card F2-06). No network: a fake encoder."""

import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import numpy as np
import psycopg
import pytest
from pgvector.psycopg import register_vector

from dupla_entrada.config import settings
from dupla_entrada.rag.chunking import Chunk, ChunkMeta, chunk_id
from dupla_entrada.rag.index import (
    index_chunks,
    metadata_json,
    needs_embedding,
    text_hash,
)

DIM = 1024
SQL = Path(__file__).resolve().parents[1] / "sql" / "010_chunk.sql"
META = ChunkMeta(
    cvm_code=9512,
    company="PETROBRAS",
    category="Fato Relevante",
    ref_date=date(2025, 3, 1),
    delivered_at=date(2025, 3, 2),
    version=1,
    link="https://example.test/doc",
    doc_type="Fato Relevante",
)


def make_chunk(text: str, position: int = 0) -> Chunk:
    return Chunk(
        chunk_id("ipe:1", "paragraph", position, text),
        "ipe:1",
        "paragraph",
        position,
        text,
        len(text.split()),
        META,
    )


class FakeEncoder:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def encode(self, texts: list[str], kind: str) -> np.ndarray:
        assert kind == "document"
        self.calls.append(len(texts))
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        out[:, 0] = 1.0
        return out


# --- pure logic ---------------------------------------------------------------


def test_text_hash_ignores_layout_noise():
    assert text_hash("a  b\n c") == text_hash("a b c")


def test_new_chunk_needs_embedding():
    assert needs_embedding(make_chunk("x"), {}, "voyage-4")


def test_same_chunk_same_model_is_skipped():
    c = make_chunk("x")
    assert not needs_embedding(
        c, {c.chunk_id: (text_hash("x"), "voyage-4")}, "voyage-4"
    )


def test_other_model_forces_re_embedding():
    c = make_chunk("x")
    assert needs_embedding(
        c, {c.chunk_id: (text_hash("x"), "voyage-4")}, "voyage-4-large"
    )


def test_stored_without_embedding_needs_embedding():
    c = make_chunk("x")
    assert needs_embedding(c, {c.chunk_id: (text_hash("x"), None)}, "voyage-4")


def test_metadata_json_serialises_dates_and_keeps_accents():
    text = metadata_json(make_chunk("x"))
    assert '"ref_date": "2025-03-01"' in text
    assert '"cvm_code": 9512' in text


# --- integration: isolated schema -----------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    connection.execute(SQL.read_text(encoding="utf-8"))
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f"DROP SCHEMA {schema} CASCADE")  # only this test's schema
        admin.close()


def count(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM chunk").fetchone()[0]


def test_index_chunks_stores_rows_with_model_and_metadata(conn):
    chunks = [make_chunk(f"texto {i}", i) for i in range(3)]

    embedded, skipped = index_chunks(conn, chunks, FakeEncoder(), "voyage-4")

    assert (embedded, skipped, count(conn)) == (3, 0, 3)
    model, company = conn.execute(
        "SELECT embedding_model, metadata->>'company' FROM chunk LIMIT 1"
    ).fetchone()
    assert (model, company) == ("voyage-4", "PETROBRAS")


def test_running_twice_embeds_nothing_the_second_time(conn):
    chunks = [make_chunk(f"texto {i}", i) for i in range(3)]
    index_chunks(conn, chunks, FakeEncoder(), "voyage-4")
    encoder = FakeEncoder()

    embedded, skipped = index_chunks(conn, chunks, encoder, "voyage-4")

    assert (embedded, skipped, count(conn)) == (0, 3, 3)
    assert encoder.calls == []  # no API call at all


def test_changing_the_model_re_embeds_in_place(conn):
    chunks = [make_chunk("texto", 0)]
    index_chunks(conn, chunks, FakeEncoder(), "voyage-4")

    embedded, _ = index_chunks(conn, chunks, FakeEncoder(), "voyage-4-large")

    assert embedded == 1 and count(conn) == 1
    assert (
        conn.execute("SELECT embedding_model FROM chunk").fetchone()[0]
        == "voyage-4-large"
    )


def test_each_batch_is_committed_so_a_crash_keeps_earlier_batches(conn):
    chunks = [make_chunk(f"texto {i}", i) for i in range(5)]

    class FailsOnSecondBatch(FakeEncoder):
        def encode(self, texts, kind):
            if self.calls:
                raise RuntimeError("API down")
            return super().encode(texts, kind)

    with pytest.raises(RuntimeError):
        index_chunks(conn, chunks, FailsOnSecondBatch(), "voyage-4", batch_size=2)
    conn.rollback()

    assert count(conn) == 2  # the first batch survived
    embedded, skipped = index_chunks(
        conn, chunks, FakeEncoder(), "voyage-4", batch_size=2
    )
    assert (embedded, skipped) == (3, 2)  # the resume only does the rest


def test_vector_roundtrip_and_cosine_search_uses_the_right_operator(conn):
    register_vector(conn)
    index_chunks(conn, [make_chunk("a", 0)], FakeEncoder(), "voyage-4")
    query = np.zeros(DIM, dtype=np.float32)
    query[0] = 1.0

    (distance,) = conn.execute(
        "SELECT embedding <=> %s FROM chunk ORDER BY embedding <=> %s LIMIT 1",
        (query, query),
    ).fetchone()

    assert distance == pytest.approx(0.0, abs=1e-6)


def test_embedding_and_model_must_both_be_set_or_both_null(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO chunk (chunk_id, origin, ref, position, text, text_hash, tokens, "
            "metadata, embedding_model) VALUES ('x','o','r',0,'t','h',1,'{}','voyage-4')"
        )
