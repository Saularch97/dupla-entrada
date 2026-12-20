-- Lexical search over chunks (card F2-07, RN-24).
-- `tsv` is computed by Postgres from `text` with the Portuguese configuration (stemming and
-- stop words), so it can never drift from the text. It is not accent-folded: "ação" and "acao"
-- stay different, which is acceptable because the corpus is written with accents.
ALTER TABLE chunk
    ADD COLUMN tsv tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', text)) STORED;

CREATE INDEX chunk_tsv_gin ON chunk USING gin (tsv);
