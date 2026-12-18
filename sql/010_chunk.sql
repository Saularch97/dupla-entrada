-- Chunks of the RAG corpus with their embeddings (card F2-06, RN-23/24).
-- One row per chunk; `chunk_id` is stable (hash of origin, ref, position and text), so
-- re-chunking the same document gives the same ids. Source of the data: CVM ("Fonte: CVM").
CREATE TABLE chunk (
    chunk_id         text PRIMARY KEY,
    origin           text NOT NULL,          -- 'ipe:<sequence_no>' (audit reports come later)
    ref              text NOT NULL,          -- section name, 'Art. 5', 'paragraph'...
    position         integer NOT NULL,       -- order inside the origin
    text             text NOT NULL,
    text_hash        text NOT NULL,          -- sha256 of the normalised text
    tokens           integer NOT NULL,
    metadata         jsonb NOT NULL,         -- RN-23: cvm_code, company, category, dates, link...
    embedding        vector(1024),
    embedding_model  text,                   -- changing the model means re-embedding everything
    embedded_at      timestamptz,
    CHECK ((embedding IS NULL) = (embedding_model IS NULL))
);

CREATE INDEX chunk_origin_idx ON chunk (origin);

-- Approximate nearest neighbours by cosine distance (`<=>`). m and ef_construction are the
-- pgvector defaults; recall against exact search is measured in scripts/hnsw_recall.py.
CREATE INDEX chunk_embedding_hnsw ON chunk
    USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
