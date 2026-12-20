-- Document frequency of every lexeme in `chunk.tsv` (card F2-10).
-- `ts_rank_cd` ignores how rare a word is, so a long question full of common words buries the
-- one rare word that matters. The "rare" lexical mode keeps only lexemes found in at most a
-- fraction of the chunks, using this table. It is a snapshot: refresh it after (re)indexing with
-- `SELECT refresh_lexeme_stat()`.
CREATE TABLE lexeme_stat (
    lexeme text PRIMARY KEY,
    ndoc   integer NOT NULL      -- number of chunks containing it
);

CREATE FUNCTION refresh_lexeme_stat() RETURNS integer LANGUAGE plpgsql AS $$
DECLARE n integer;
BEGIN
    DELETE FROM lexeme_stat;
    INSERT INTO lexeme_stat (lexeme, ndoc)
        SELECT word, ndoc FROM ts_stat('SELECT tsv FROM chunk');
    GET DIAGNOSTICS n = ROW_COUNT;
    RETURN n;
END $$;

SELECT refresh_lexeme_stat();
