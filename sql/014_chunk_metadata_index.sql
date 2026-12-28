-- The company and category filters are `metadata @> ...`. Without this index a filtered search
-- read the whole table to find one company's chunks: about 65 s on a freshly woken database.
CREATE INDEX chunk_metadata_gin ON chunk USING gin (metadata jsonb_path_ops);
