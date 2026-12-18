# IPE PDF text extraction: quality report

Fonte: CVM (ODbL).

Sample: 3,788 distinct PDFs, 67,773 pages.
Suspect page: fewer than 300 letters/digits.

## Documents by status

| Status | Documents | Share |
|---|---:|---:|
| ok | 2,581 | 68.1% |
| partial | 1,134 | 29.9% |
| no_text | 73 | 1.9% |
| error | 0 | 0.0% |

## By category (share of documents)

| Category | Docs | ok | partial | no_text | error |
|---|---:|---:|---:|---:|---:|
| Comunicado ao Mercado | 2,553 | 69.0% | 28.7% | 2.4% | 0.0% |
| Dados Econômico-Financeiros | 483 | 26.5% | 72.5% | 1.0% | 0.0% |
| Estatuto Social | 94 | 77.7% | 22.3% | 0.0% | 0.0% |
| Fato Relevante | 652 | 94.2% | 4.6% | 1.2% | 0.0% |
| Política de Dividendos | 6 | 83.3% | 16.7% | 0.0% | 0.0% |

## Useful characters per page (distribution)

| p5 | p10 | p25 | median | p75 | p95 |
|---:|---:|---:|---:|---:|---:|
| 19 | 70 | 373 | 975 | 1,921 | 3,112 |

Suspect pages: 14,290 of 67,773 (21.1%).

Pages near the threshold (how sensitive is 300?):

| Range | Pages |
|---|---:|
| 0-49 | 5,780 |
| 50-149 | 3,587 |
| 150-299 | 4,923 |
| 300-449 | 5,261 |
| 450-599 | 4,681 |

## `-layout` vs default mode

| PDF | Mode | Pages | Lines | Mean line length | Useful chars |
|---|---|---:|---:|---:|---:|
| 000a1cda63 | default | 40 | 1,291 | 12 | 13,178 |
| 000a1cda63 | -layout | 40 | 646 | 82 | 13,178 |
| 000d9d2b58 | default | 2 | 507 | 13 | 4,892 |
| 000d9d2b58 | -layout | 2 | 97 | 139 | 4,892 |
| 00420da1d0 | default | 1 | 12 | 61 | 592 |
| 00420da1d0 | -layout | 1 | 12 | 73 | 592 |
| 0045926d77 | default | 4 | 693 | 16 | 8,195 |
| 0045926d77 | -layout | 4 | 244 | 119 | 8,195 |
| 006923ace4 | default | 21 | 772 | 37 | 23,185 |
| 006923ace4 | -layout | 21 | 553 | 77 | 23,185 |
