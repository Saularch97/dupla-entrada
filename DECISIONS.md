# Decisions

Format: what I measured, what I found, what I changed, the limit. Newest last. First draft, closes phase 1.
Data source: CVM, Portal Dados Abertos (ODbL). "Fonte: CVM".

| # | Decision | Evidence | Limit |
|---|---|---|---|
| 1 | Money is `numeric(28,10)`, Python `Decimal`, never float | max `\|value\|` in 2025 DFP = 3.07e12 (13 digits), 10 decimals in every file | a value above 1e18 would fail the load, loudly |
| 2 | Convert scale at load time, keep `original_value` and `scale`; a CHECK enforces `value_brl = original * factor` | `ESCALA_MOEDA` has `MIL` **and** `UNIDADE` (spec said only MIL) | spec correction F2 |
| 3 | Per-share accounts (3.99 and children) are never scaled | EPS of Itaú ON was 4050 instead of 4.05 (1000x) until F1-09; migration 005 fixed 11,573 rows | any other per-share account outside 3.99 would need a rule |
| 4 | Current document = highest `VERSAO`, view `v_current_dfp_document`; old rows are kept | 76 of 674 documents are restated (v2: 62, v3: 14); statement files only contain the latest version | RN-04 "history preserved" is true for the index, not for the CVM statement files |
| 5 | `is_current` column removed in favour of the view | a stored flag can go stale after a restatement | none |
| 6 | 119 keys whose raw file has two different values are NOT loaded (Brasil Terrenos Holding, Banco Votorantim) | `data/rejects/*.conflicts.jsonl` | those two companies have explicit gaps, not guesses; golden skips them too |
| 7 | Registry `AUDITOR` is not loaded | the column mixes firms and individual people (privacy, RN-03) | auditor info will come from the audit report (F2) |
| 8 | Entity resolution: exact code/CNPJ, exact normalized alias, then trigram. Thresholds floor 0.5, accept 0.6, margin 0.1 | grid of 225 combinations over 36 names: 34 correct, 0 wrong. floor 0.4 let "banco" through | tuned on the same 36 names: optimistic. Dev set only |
| 9 | A shared generic word must not carry a match: score = word_similarity x token coverage | E4 found "Xyzzy Holdings" resolved to ALFA HOLDINGS (score 0.6); after the fix it is NotFound and the 36-name set went from 33 to 34 correct | typos with a word below 0.8 string ratio count as uncovered |
| 10 | Cancelled companies never win silently over a living one | "Banco Santander" exact-matched a cancelled company | a user who really wants a cancelled company must type the code |
| 11 | Metric rules are positional or by name, never by one fixed code | net_income at 3.09 / 3.11 / 3.13; equity at 2.03 / 2.05 / 2.07 / 2.08; whole 2025 population: 674 company-years | tested on 2025 only (2024 ZIP not loaded, D-06 open) |
| 12 | `gross_debt` needs both loan accounts or it is "not available", never zero or a smaller sum | 4 non-financials have none (leasing, insurers) | banks: cut from the MVP (deposits are the business) |
| 13 | EPS is answered per share class (3.99.01.NN), never as one number | parent 3.99.01 is 0 for most companies; class order varies (Vale: PNA first) | basic EPS only |
| 14 | ROE uses period-end equity; non-positive equity is "undefined" | simplicity, stated in the answer | not comparable with analysts' average-equity ROE |
| 15 | YoY growth reads the `PENÚLTIMO` column of the same document | avoids D-06 (needs the 2024 ZIP) | the previous value is as restated in the current document |
| 16 | Verifier tolerance = half a unit of the last digit shown; years are checked against result periods | E8: 112 mutants, 112 rejected, 0 false alarms on 24 correct answers | does not catch a real number attached to the wrong company or metric (see scripts/eval_verifier.py) |
| 17 | Golden set built by `evals/golden.py` from the raw CSVs, no import of `metrics/`; split by company (20% test), test files frozen by sha256 | E1 3,256 dev + 742 test cases, E2 1,503 + 350, all 100% | catches plumbing errors, not a wrong rule: 30 hand-checked values still pending (`golden/manual_validation.md`) |

| 18 | IPE document key is `numSequencia` (from the link); versions are grouped by the protocol without its version digits (`doc_key`); all rows kept, view `v_current_ipe_document` picks the highest | 143,622 rows in 2024-2026: `Protocolo_Entrega` repeats (921 pairs), spans several categories (93) and is empty for "Relatório Proventos"; v1 `...0104537811-36` and v2 `...0204537811-36` are the same document; 616 rows are exact duplicates across files | spec section 4 key (`delivery_protocol` + version) is wrong: spec correction. A re-presentation with a changed subject or kind is not linked to its old version |
| 19 | Corpus = current IPE documents of the 30-company MVP universe, delivered since 2024: Fato Relevante, Comunicado ao Mercado (without Art. 12 stake declarations), Política de Dividendos, Estatuto Social, and from "Dados Econômico-Financeiros" only press releases and management analysis reports | of 16,306 current "Dados Econômico-Financeiros" documents, most are full statements, trustee and rating reports; all-company candidates would be 42,807 documents (about 29 h of downloads), the universe gives **3,802** (about 2.6 h, about 630 MB) | time and size per document are hypotheses (3 sample PDFs); F2-02 replaces them with measurements |
| 20 | MVP universe = D-02's 10 companies + Jalles Machado + 19 proposed to cover the sectors D-02 lists (`seeds/mvp_universe.csv`, table `universe_company`) | the DB has 674 companies with a 2025 DFP; D-02 only named 11 | the 19 are my proposal, not verified as the best choice; editing the CSV and reloading is enough |

Open: D-06 (needs the 2024 ZIP, ask before downloading), 30 manual values, spec corrections (items 2, 4, 18).
