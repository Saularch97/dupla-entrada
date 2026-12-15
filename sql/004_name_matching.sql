-- Card F1-08: company-name matching with pg_trgm. One normalization, written once in SQL,
-- used both to index the aliases and to normalize the user's text, so they cannot drift.

-- unaccent() is only STABLE, and an index expression must be IMMUTABLE: wrap it with a fixed dictionary.
CREATE FUNCTION immutable_unaccent(text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
    AS $$ SELECT unaccent('unaccent', $1) $$;

-- "Petrobrás", "PETROBRAS S.A." and "petrobras" all become "petrobras".
-- Steps: lowercase + remove accents -> punctuation to spaces -> "bco" = "banco"
--        -> drop legal-form words (S.A., Cia, Ltda...) -> collapse spaces.
CREATE FUNCTION normalize_name(text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
    AS $$
    SELECT btrim(regexp_replace(
        regexp_replace(
            regexp_replace(
                regexp_replace(lower(immutable_unaccent($1)), '[^a-z0-9]+', ' ', 'g'),
                '\mbco\M', 'banco', 'g'),
            '\m(s a|sa|cia|companhia|ltda|ltd|inc|nv)\M', ' ', 'g'),
        '\s+', ' ', 'g'))
    $$;

CREATE INDEX company_alias_norm_exact ON company_alias (normalize_name(alias));
CREATE INDEX company_alias_norm_trgm ON company_alias USING gin (normalize_name(alias) gin_trgm_ops);
