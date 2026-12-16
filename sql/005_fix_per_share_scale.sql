-- F1-09: per-share accounts (3.99 and children) are in reais even when the file says ESCALA_MOEDA = MIL.
-- The loader multiplied them by 1000. The original value is intact, so only scale and value_brl change.
-- Idempotent: after the first run no row matches.
UPDATE dfp_account
SET scale = 'unit', value_brl = original_value
WHERE (account_code = '3.99' OR account_code LIKE '3.99.%') AND scale = 'thousand';
