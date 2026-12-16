-- Card F2-01 (RN-18, D-02): the MVP universe and the rule that picks which IPE documents
-- enter the corpus. Both are data, not code, so the corpus budget is a query anyone can rerun.

CREATE TABLE universe_company (
    cvm_code  integer PRIMARY KEY REFERENCES company (cvm_code),
    reason    text NOT NULL
);

-- Current IPE documents of the universe worth downloading (decision 19):
--   * Fato Relevante, Comunicado ao Mercado, Política de Dividendos, Estatuto Social;
--   * from Dados Econômico-Financeiros only press releases and management analysis reports
--     (the rest is full statements, trustee and rating reports: numbers belong to SQL);
--   * not the Art. 12 stake declarations (same kind of noise as the ignored F19 category).
CREATE VIEW v_corpus_candidate AS
SELECT d.*
FROM v_current_ipe_document d
JOIN universe_company u USING (cvm_code)
WHERE d.delivered_at >= DATE '2024-01-01'
  AND (
        d.category IN ('Fato Relevante', 'Política de Dividendos', 'Estatuto Social')
     OR (d.category = 'Comunicado ao Mercado' AND d.kind NOT LIKE 'Declaração de % Participação Acionária Relevante%')
     OR (d.category = 'Dados Econômico-Financeiros' AND d.doc_type IN ('Press-release', 'Relatório de Análise Gerencial'))
  );
