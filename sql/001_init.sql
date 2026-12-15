-- Initial schema (card F1-03, spec section 4). Tables for phase 1.
-- `chunk` and `ipe_document` wait for phase 2. Source of the data: CVM (ODbL), "Fonte: CVM".
--
-- Measured on the 2025 DFP ZIP before writing this file:
--   * biggest |value_brl| = 3,066,169,000,000 (13 digits)  -> numeric(28,10) has 18 integer digits
--   * VL_CONTA always has 10 decimals                       -> scale 10 keeps every value exact
--   * (cvm_code, ref_date, version) is NOT unique in the DFP index (Banco Votorantim has two
--     documents)                                            -> dfp_document is keyed by doc_id
--   * the same primary key of dfp_account repeats in the source files; 119 repeated keys carry
--     DIFFERENT values                                      -> the loader (F1-06) must not hide them

CREATE TABLE company (
    cvm_code    integer PRIMARY KEY CHECK (cvm_code > 0),     -- RN-01: the key is CD_CVM as an integer
    cnpj        text,                                          -- NOT unique: foreign issuers share 00.000.000/0000-00 (F8)
    legal_name  text NOT NULL,
    trade_name  text,
    sector      text,
    status      text,
    plan_type   text CHECK (plan_type IN ('bank', 'non_financial')),  -- RN-08
    auditor     text
    -- No contact or natural-person columns on purpose (RN-03).
);

CREATE TABLE company_alias (
    cvm_code  integer NOT NULL REFERENCES company (cvm_code),
    alias     text NOT NULL CHECK (alias <> ''),
    source    text NOT NULL CHECK (source IN ('legal_name', 'trade_name', 'dfp_name', 'manual', 'user')),
    PRIMARY KEY (cvm_code, alias)
);

CREATE TABLE dfp_document (
    doc_id       integer PRIMARY KEY,                          -- ID_DOC, only present in the DFP index
    cvm_code     integer NOT NULL REFERENCES company (cvm_code),
    ref_date     date NOT NULL,
    version      integer NOT NULL CHECK (version >= 1),
    doc_category text NOT NULL,
    received_at  date NOT NULL,
    doc_link     text,
    is_current   boolean NOT NULL DEFAULT false               -- D-06: highest version of the fiscal year
);

-- The statements have no ID_DOC: they join on (cvm_code, ref_date, version). Not unique (see above);
-- the tie-break rule is decided in F1-05, which may then add a stricter constraint.
CREATE INDEX dfp_document_period ON dfp_document (cvm_code, ref_date, version);
-- At most one current document per company and reference date.
CREATE UNIQUE INDEX dfp_document_one_current ON dfp_document (cvm_code, ref_date) WHERE is_current;

CREATE TABLE dfp_account (
    cvm_code          integer NOT NULL REFERENCES company (cvm_code),
    ref_date          date NOT NULL,
    version           integer NOT NULL CHECK (version >= 1),
    statement         text NOT NULL CHECK (statement IN ('BPA', 'BPP', 'DRE', 'DRA', 'DFC_MD', 'DFC_MI', 'DMPL', 'DVA')),
    scope             text NOT NULL CHECK (scope IN ('consolidated', 'individual')),
    period_order      text NOT NULL CHECK (period_order IN ('latest', 'previous')),
    account_code      text NOT NULL CHECK (account_code <> ''),
    column_name       text NOT NULL DEFAULT '',                -- COLUNA_DF, only in DMPL; part of the key, so never NULL
    account_name      text NOT NULL,
    original_value    numeric(28, 10) NOT NULL,                -- VL_CONTA exactly as in the file
    scale             text NOT NULL CHECK (scale IN ('unit', 'thousand')),  -- ESCALA_MOEDA: UNIDADE, MIL
    value_brl         numeric(28, 10) NOT NULL,                -- RN-07: in reais, converted at load time
    period_start      date,
    fiscal_year_end   date NOT NULL,                           -- RN-05: the period of a value, never the file year
    is_fixed_account  boolean NOT NULL,
    source_file       text NOT NULL,
    PRIMARY KEY (cvm_code, ref_date, version, statement, scope, period_order, account_code, column_name),
    -- The database itself refuses a value that does not match its scale.
    CHECK (value_brl = original_value * CASE scale WHEN 'thousand' THEN 1000 ELSE 1 END),
    CHECK (period_start IS NULL OR period_start <= fiscal_year_end)
);

CREATE TABLE audit_report (
    cvm_code            integer NOT NULL REFERENCES company (cvm_code),
    ref_date            date NOT NULL,
    version             integer NOT NULL CHECK (version >= 1),
    report_type         text NOT NULL,                         -- TP_PARECER_DECL
    item_no             integer NOT NULL,                      -- NUM_ITEM_PARECER_DECL
    audit_opinion_type  text CHECK (audit_opinion_type IN ('unqualified', 'qualified', 'disclaimer', 'adverse')),
    text                text NOT NULL,
    PRIMARY KEY (cvm_code, ref_date, version, report_type, item_no)
    -- audit_opinion_type is NULL for board declarations (TP_RELAT_AUD is empty in the source).
);

CREATE TABLE ingest_run (
    run_id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file           text NOT NULL,
    sha256         text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    last_modified  timestamptz,
    rows_loaded    integer CHECK (rows_loaded >= 0),
    rows_rejected  integer CHECK (rows_rejected >= 0),
    status         text NOT NULL CHECK (status IN ('new', 'changed', 'unchanged', 'failed')),
    started_at     timestamptz NOT NULL DEFAULT now()
);
