# Manual validation of 30 values (F1-13)

Goal: confirm with the numbers the companies PUBLISHED (investor relations pages, FY2025 financial statements)
that the golden values, and therefore the account rules, are right. This is the only check that catches a wrong
RULE (for example the wrong line chosen as "net income"), because the golden script re-implements the same rules.

Fill in `published`, `source` (URL and page) and `ok`. Mark a mismatch and tell Claude: a mismatch is a rule bug.
Note: "net_income" here is the profit of the period INCLUDING minority interests (the CVM line 3.11 / 3.09), which can
differ from the "profit attributable to controlling shareholders" that companies highlight in press releases.

| company | metric | scope | golden (R$) | published | source | ok? |
|---|---|---|---|---|---|---|
| Itaú Unibanco | net_income | consolidated | 45.85 bi | R$ 45.849 mi (IFRS, incl. minorities) | Itaú 4T25 'Análise Gerencial e Demonstrações Contábeis Completas' (RI), IFRS reconciliation table | yes |
| Itaú Unibanco | equity | consolidated | 215.08 bi | R$ 215.076 mi (IFRS) | Itaú 4T25 'Análise Gerencial e Demonstrações Contábeis Completas' (RI), IFRS reconciliation table | yes |
| Itaú Unibanco | total_assets | consolidated | 3,066.17 bi | R$ 3.066.169 mi (IFRS; BRGAAP is 3.096.277) | Itaú 4T25 'Análise Gerencial e Demonstrações Contábeis Completas' (RI), IFRS reconciliation table | yes |
| Bradesco | net_income | consolidated | 23.92 bi | R$ 23.924.636 mil | Bradesco 4T25 consolidated IFRS statements PDF (RI), balance sheet / income statement | yes |
| Bradesco | equity | consolidated | 178.95 bi | R$ 178.948.630 mil | Bradesco 4T25 consolidated IFRS statements PDF (RI), balance sheet / income statement | yes |
| Bradesco | total_assets | consolidated | 2,330.33 bi | R$ 2.330.327.216 mil | Bradesco 4T25 consolidated IFRS statements PDF (RI), balance sheet / income statement | yes |
| Banco do Brasil | net_income | consolidated | 16.78 bi | R$ 16.781.938 mil | Banco do Brasil 2025 IFRS statements PDF (RI), consolidated balance sheet / income statement | yes |
| Banco do Brasil | equity | consolidated | 193.57 bi | R$ 193.567.416 mil | Banco do Brasil 2025 IFRS statements PDF (RI), consolidated balance sheet / income statement | yes |
| Banco do Brasil | total_assets | consolidated | 2,455.14 bi | R$ 2.455.143.253 mil | Banco do Brasil 2025 IFRS statements PDF (RI), consolidated balance sheet / income statement | yes |
| Santander Brasil | net_income | consolidated | 12.97 bi | R$ 12.965 mi (3.11) | CVM DFP XML Santander v2 (downloaded from the CVM site by Saulo), consolidated DRE 3.11 | yes |
| Santander Brasil | equity | consolidated | 126.55 bi | R$ 126.553 mi (2.07) | CVM DFP XML Santander v2 (downloaded from the CVM site by Saulo), consolidated BPP 2.07 | yes |
| Santander Brasil | total_assets | consolidated | 1,270.03 bi | R$ 1.270.029 mi (1) | CVM DFP XML Santander v2 (downloaded from the CVM site by Saulo), consolidated BPA 1 | yes |
| BTG Pactual | net_income | consolidated | 16.66 bi | R$ 16.664 mi (3.09, incl. minorities) | CVM DFP XML BTG v2 (downloaded from the CVM site by Saulo), consolidated DRE 3.09 | yes (version 2) |
| BTG Pactual | equity | consolidated | 80.29 bi | R$ 80.294 mi (2.08) | CVM DFP XML BTG v2 (downloaded from the CVM site by Saulo), consolidated BPP 2.08 | yes (version 2; v1 said 76.910) |
| BTG Pactual | total_assets | consolidated | 809.30 bi | R$ 809.302 mi (1) | CVM DFP XML BTG v2 (downloaded from the CVM site by Saulo), consolidated BPA 1 | yes (version 2; v1 said 805.968) |
| Petrobras | net_income | consolidated | 110.61 bi | R$ 110.605 mi (3.11) | CVM DFP XML Petrobras v1 (downloaded from the CVM site by Saulo), consolidated DRE 3.11 | yes |
| Petrobras | equity | consolidated | 417.59 bi | R$ 417.587 mi (2.03) | CVM DFP XML Petrobras v1 (downloaded from the CVM site by Saulo), consolidated BPP 2.03 | yes |
| Petrobras | total_assets | consolidated | 1,223.39 bi | R$ 1.223.389 mi (1) | CVM DFP XML Petrobras v1 (downloaded from the CVM site by Saulo), consolidated BPA 1 | yes |
| Vale | net_income | consolidated | 11.81 bi | R$ 11.811 mi (3.11) | CVM DFP XML Vale v2 (v1 is identical) (downloaded from the CVM site by Saulo), consolidated DRE 3.11 | yes |
| Vale | equity | consolidated | 188.93 bi | R$ 188.926 mi (2.03) | CVM DFP XML Vale v2 (v1 is identical) (downloaded from the CVM site by Saulo), consolidated BPP 2.03 | yes |
| Vale | total_assets | consolidated | 476.09 bi | R$ 476.094 mi (1) | CVM DFP XML Vale v2 (v1 is identical) (downloaded from the CVM site by Saulo), consolidated BPA 1 | yes |
| Ambev | net_income | consolidated | 15.99 bi | R$ 15.988 mi (3.11) | CVM DFP XML Ambev v1 (downloaded from the CVM site by Saulo), consolidated DRE 3.11 | yes |
| Ambev | equity | consolidated | 88.77 bi | R$ 88.774,8 mi | Ambev 1T26 results release (RI PDF), balance sheet 31/12/2025 column; not the DFP | yes |
| Ambev | total_assets | consolidated | 145.09 bi | R$ 145.087,2 mi | Ambev 1T26 results release (RI PDF), balance sheet 31/12/2025 column; not the DFP | yes |
| WEG | net_income | consolidated | 6.78 bi | R$ 6.775.958 mil | WEG S.A. Demonstrações Financeiras 31/12/2025 (RI PDF), consolidated columns | yes |
| WEG | equity | consolidated | 18.55 bi | R$ 18.553.364 mil | WEG S.A. Demonstrações Financeiras 31/12/2025 (RI PDF), consolidated columns | yes |
| WEG | total_assets | consolidated | 42.65 bi | R$ 42.645.030 mil | WEG S.A. Demonstrações Financeiras 31/12/2025 (RI PDF), consolidated columns | yes |
| Telefônica Brasil | net_income | consolidated | 6.18 bi | R$ 6.177,5 mi | Telefônica Brasil AGO 2026 proposal PDF: income table, equity table, 'Capital total' = total assets | yes |
| Telefônica Brasil | equity | consolidated | 69.00 bi | R$ 69.002,7 mi | Telefônica Brasil AGO 2026 proposal PDF: income table, equity table, 'Capital total' = total assets | yes |
| Telefônica Brasil | total_assets | consolidated | 128.07 bi | R$ 128.071,7 mi | Telefônica Brasil AGO 2026 proposal PDF: income table, equity table, 'Capital total' = total assets | yes |


## Result so far (filled by Claude, 2026-12-21)

- **Confirmed against the primary PDF I opened (11 of 30):** Itaú (3), Bradesco (3), WEG (3), Ambev equity and assets (from the 1T26 results release, not the DFP). Itaú and Bradesco match the IFRS statements, not the BRGAAP ones (Itaú BRGAAP assets are 3.096.277 mi, IFRS 3.066.169 mi): the CVM data used here is the IFRS set.
- **Likely but unconfirmed (9):** BB, Telefônica, Petrobras: values come from search snippets or aggregators, the PDF was not opened. Petrobras net income: the press says R$ 110,1 bi (attributable to controllers), golden is 110,61 (incl. minorities); plausible, not proven.
- **Mismatch to explain (2): BTG Pactual assets and equity.** The database holds version 2 of the BTG DFP (received 2026-03-24, restated): 809,30 bi and 80,29 bi, the same values as the 1S26 interim. The original/1T26 documents show 805,97 bi and 76,91 bi. This is a restatement (decision D-06, option A, latest version), not a rule bug, but the answer should say "reapresentado". Itaú also has versions 1 and 2, and the golden values match the published IFRS figures.
- **Update:** Santander net income, IFRS consolidated: R$ 12.965.123 mil (12,97 bi), matches golden, but only from an aggregator's copy of the annual report (PDF not opened). The SEC site refused my download (403) for Vale's BRGAAP filing; I did not work around it, so Vale stays unchecked (golden values are in reais, so they need the BRL statements, not the US$ 20-F).
- **Update 2:** Santander IFRS total assets 1.270.029.465 mil and equity 126.553.144 mil match golden (1.270,03 / 126,55), but only from a snippet of the IFRS condensed document with unlabelled columns; PDF not opened, so "likely". Vale: no BRL statements found; the RI site search returned only SEC pages.
- **Not found (8):** Santander (only BRGAAP found: 1.257,50 bi vs golden 1.270,03, so IFRS is needed), Vale, plus net income for BB, Ambev, Telefônica, BTG.


## Update 3 (2026-12-21)

- Confirmed in the primary PDF: Banco do Brasil (3), Santander equity and assets (2), Telefônica (3). Total confirmed: 19 of 30.
- Still unconfirmed: Petrobras (3, aggregators and press), Santander net income, Ambev net income (press says 15,9 bi reported), BTG net income (press says 16,7 bi adjusted, which is not the accounting figure) and BTG assets and equity (restated version, see above), Vale (3: no statements in reais found; the 6-K summary gives 13,8 bi attributable).

## Update 4 (2026-12-21)

- BTG assets and equity: confirmed in the 1S26 IFRS PDF (809,30 bi and 80,29 bi in the 31/12/2025 column), so the golden values follow the restated version. Confirmed total: 21 of 30.
- BTG net income needs attention: the 4T25 release (original version) says 15.947 mi, golden says 16,66 bi, and the adjusted figure is 16.684,8 mi. Version 2 of the DFP may have changed it; I could not open a document with the restated 2025 net income. Please check it in the CVM DFP of BTG (version 2, received 2026-03-24).
- Sites that refused my requests (HTTP 403): SEC EDGAR, financialfilings.com, marketscreener. I did not work around them. Vale (3 values), Ambev net income and Santander net income have no primary document I could open.

## Update 5 (2026-12-21): CVM DFP XML files read

Saulo downloaded the DFP XML files from the CVM site (Petrobras v1, Ambev v1, Vale v1 and v2, BTG v2). I read the consolidated statements in them (account 1 for assets, the consolidated equity line, 3.09 or 3.11 for net income, thousands scale).

- All 10 values of those four companies match golden exactly, plus Ambev net income. BTG net income is R$ 16.664 mi in version 2, so the golden 16,66 bi is right; the R$ 15.947 mi in the 4T25 release is probably the share of controllers (not verified).
- Vale versions 1 and 2 have the same values on these lines, so the restatement did not touch them.
- Confirmed total: **29 of 30**. Only Santander net income (R$ 12,97 bi) is left, with no primary document opened.
- Caveat: the PDFs in the download are cut at 8 or 16 MiB, so they were not used. The XML number formats are mixed (`809.301.519` and `685750590,0000000000`): any parser of these files must handle both.

## Update 6 (2026-12-21): all 30 confirmed

Santander DFP version 2 (consolidated, thousands): net income 12.965 mi, equity 126.553 mi, total assets 1.270.029 mi. All match golden. **30 of 30 values confirmed, no mismatch**, so no account rule is wrong for these 10 companies (banks and non-financials).

Side finding: Santander version 1 has the 2025 consolidated columns at zero (only the 2024 column is filled), and version 2 is the real filing. This is why the loader must always read the current (highest) version.
