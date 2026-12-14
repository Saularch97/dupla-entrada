-- Extensions the project depends on. Idempotent: safe to run more than once.
CREATE EXTENSION IF NOT EXISTS vector;    -- embeddings and distance operators
CREATE EXTENSION IF NOT EXISTS pg_trgm;   -- fuzzy company-name matching
CREATE EXTENSION IF NOT EXISTS unaccent;  -- accent-insensitive search (F1-08)
