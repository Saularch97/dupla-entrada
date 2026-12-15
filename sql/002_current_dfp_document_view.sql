-- Card F1-05, decision D-06: which document is "current" for a company and reference date.
--
-- A view and not a stored flag: it is computed from the rows, so it can never drift
-- from the data (a flag would need updating on every insert). The table has ~800 rows
-- per year, so the window function costs nothing.
--
-- Order: highest version first. Ties (Banco Votorantim 2025 v1 has two ID_DOC in the
-- CVM index) are broken by the latest received_at, then the highest doc_id.
CREATE VIEW v_current_dfp_document AS
SELECT doc_id, cvm_code, ref_date, version, doc_category, received_at, doc_link,
       version > 1 AS is_restated  -- D-06: flag "restated" when VERSAO > 1
FROM (
    SELECT d.*,
           row_number() OVER (
               PARTITION BY cvm_code, ref_date
               ORDER BY version DESC, received_at DESC, doc_id DESC
           ) AS position
    FROM dfp_document d
) ranked
WHERE position = 1;
