-- Number of chunks and their average length in words, which BM25 needs. Stored because computing
-- it reads the whole table (about 65 s on a freshly woken database). Refreshed together with
-- `lexeme_stat`, so it is still `SELECT refresh_lexeme_stat()` after (re)indexing.
CREATE TABLE chunk_stat (
    one    boolean PRIMARY KEY DEFAULT true CHECK (one),   -- a single row
    n      integer NOT NULL,
    avgdl  double precision NOT NULL
);

CREATE OR REPLACE FUNCTION refresh_lexeme_stat() RETURNS integer LANGUAGE plpgsql AS $$
DECLARE words integer;
BEGIN
    DELETE FROM lexeme_stat;
    INSERT INTO lexeme_stat (lexeme, ndoc)
        SELECT word, ndoc FROM ts_stat('SELECT tsv FROM chunk');
    GET DIAGNOSTICS words = ROW_COUNT;
    DELETE FROM chunk_stat;
    INSERT INTO chunk_stat (n, avgdl)
        SELECT count(*), coalesce(avg((SELECT sum(cardinality(u.positions)) FROM unnest(tsv) u)), 1)
        FROM chunk;
    RETURN words;
END $$;

-- the agent searches with the read-only role, when it exists (the role script lists the table too)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dupla_readonly') THEN
        GRANT SELECT ON chunk_stat TO dupla_readonly;
    END IF;
END $$;

SELECT refresh_lexeme_stat();
