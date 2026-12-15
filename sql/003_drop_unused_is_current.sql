-- Card F1-05 follow-up: `is_current` (migration 001) is replaced by the view, so it is dead weight.
-- The view expanded `d.*` and therefore depends on the column: drop the view first,
-- drop the column (its partial index goes with it), then recreate the view with
-- an explicit column list so this cannot happen again.
DROP VIEW v_current_dfp_document;

ALTER TABLE dfp_document DROP COLUMN is_current;

CREATE VIEW v_current_dfp_document AS
SELECT doc_id, cvm_code, ref_date, version, doc_category, received_at, doc_link,
       version > 1 AS is_restated  -- D-06: flag "restated" when VERSAO > 1
FROM (
    SELECT doc_id, cvm_code, ref_date, version, doc_category, received_at, doc_link,
           row_number() OVER (
               PARTITION BY cvm_code, ref_date
               ORDER BY version DESC, received_at DESC, doc_id DESC
           ) AS position
    FROM dfp_document
) ranked
WHERE position = 1;
