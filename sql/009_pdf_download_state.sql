-- Card F2-02 (RN-19): states and bookkeeping of the PDF download.
-- States follow the card: pending, ok, not_pdf, error, suspect. Nothing was downloaded
-- yet, so every existing row is 'pending' and the old state names can be replaced.
ALTER TABLE ipe_document DROP CONSTRAINT ipe_document_download_status_check;
ALTER TABLE ipe_document
    ADD CONSTRAINT ipe_document_download_status_check
    CHECK (download_status IN ('pending', 'ok', 'not_pdf', 'error', 'suspect'));
ALTER TABLE ipe_document
    ADD COLUMN attempts      integer NOT NULL DEFAULT 0,
    ADD COLUMN last_error    text,                  -- why the last attempt failed, or what a non-PDF said
    ADD COLUMN size_bytes    bigint,
    ADD COLUMN downloaded_at timestamptz;
