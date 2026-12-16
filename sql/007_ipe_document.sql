-- Card F2-01 (RN-18): catalog of IPE documents (material facts, market notices, ...).
-- Only the index lives here. The PDFs are downloaded in F2-02, which fills sha256,
-- download_status, pages and useful_chars.
--
-- Measured on the 2024, 2025 and 2026 IPE CSVs (143,622 rows) before writing this file:
--   * `Protocolo_Entrega` is NOT a document key: one protocol carries several documents
--     (921 repeated protocol+version pairs, 93 protocols with more than one category) and it is
--     empty for "Relatório Proventos".
--   * The link has `numSequencia`, unique per document (the only repeats are 616 identical rows).
--     It is the primary key.
--   * The protocol embeds the version: ...0104537811-36 (v1) and ...0204537811-36 (v2) are the
--     same document. Removing those two digits gives `doc_key`, shared by all its versions.
--   * Versions live in separate rows (and may sit in different yearly files), so every row is
--     kept and the view picks the current one, as for the DFP (decision 4).

CREATE TABLE ipe_document (
    sequence_no       bigint PRIMARY KEY,                       -- numSequencia from the download link
    delivery_protocol text NOT NULL,                            -- Protocolo_Entrega, shared by several documents
    doc_key           text NOT NULL,                            -- protocol without the version digits
    version           integer NOT NULL CHECK (version >= 1),
    cvm_code          integer NOT NULL REFERENCES company (cvm_code),
    category          text NOT NULL,
    doc_type          text NOT NULL DEFAULT '',                 -- Tipo
    kind              text NOT NULL DEFAULT '',                 -- Especie
    subject           text NOT NULL DEFAULT '',                 -- Assunto
    ref_date          date,                                     -- Data_Referencia
    delivered_at      date NOT NULL,                            -- Data_Entrega
    presentation      text NOT NULL,                            -- AP, RE or RC
    link              text NOT NULL,
    sha256            text,                                     -- filled by F2-02
    download_status   text NOT NULL DEFAULT 'pending'
                      CHECK (download_status IN ('pending', 'downloaded', 'not_pdf', 'failed')),
    pages             integer,                                  -- filled by F2-03
    useful_chars      integer                                   -- filled by F2-03
);

CREATE INDEX ipe_document_company_category ON ipe_document (cvm_code, category, delivered_at);
CREATE INDEX ipe_document_status ON ipe_document (download_status);

-- A document is current when no row of the same document (same key, subject, kind...) has a
-- higher version. rank() keeps ties: two attachments of one delivery with the same subject stay.
CREATE VIEW v_current_ipe_document AS
SELECT sequence_no, delivery_protocol, doc_key, version, cvm_code, category, doc_type, kind,
       subject, ref_date, delivered_at, presentation, link, sha256, download_status, pages,
       useful_chars
FROM (
    SELECT d.*,
           rank() OVER (
               PARTITION BY cvm_code, doc_key, category, doc_type, kind, subject
               ORDER BY version DESC
           ) AS position
    FROM ipe_document d
) ranked
WHERE position = 1;
