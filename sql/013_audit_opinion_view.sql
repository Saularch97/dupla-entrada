-- Current auditor's opinion per company and fiscal year (card F2-11, E5).
-- `audit_report` keeps every row of the DFP `parecer` file, every version (as for statements, the
-- highest `version` is the current one). `TP_RELAT_AUD` arrives on the auditor's report rows only,
-- so the class of the opinion is answered from here, never from the report text (not a RAG job).
CREATE VIEW v_current_audit_opinion AS
SELECT DISTINCT ON (cvm_code, ref_date)
       cvm_code, ref_date, version, audit_opinion_type
FROM audit_report
WHERE report_type = 'Relatório do Auditor Independente'
  AND audit_opinion_type IS NOT NULL
ORDER BY cvm_code, ref_date, version DESC;
