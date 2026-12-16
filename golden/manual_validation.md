# Manual validation of 30 values (F1-13)

Goal: confirm with the numbers the companies PUBLISHED (investor relations pages, FY2025 financial statements)
that the golden values, and therefore the account rules, are right. This is the only check that catches a wrong
RULE (for example the wrong line chosen as "net income"), because the golden script re-implements the same rules.

Fill in `published`, `source` (URL and page) and `ok`. Mark a mismatch and tell Claude: a mismatch is a rule bug.
Note: "net_income" here is the profit of the period INCLUDING minority interests (the CVM line 3.11 / 3.09), which can
differ from the "profit attributable to controlling shareholders" that companies highlight in press releases.

| company | metric | scope | golden (R$) | published | source | ok? |
|---|---|---|---|---|---|---|
| Itaú Unibanco | net_income | consolidated | 45.85 bi | | | |
| Itaú Unibanco | equity | consolidated | 215.08 bi | | | |
| Itaú Unibanco | total_assets | consolidated | 3,066.17 bi | | | |
| Bradesco | net_income | consolidated | 23.92 bi | | | |
| Bradesco | equity | consolidated | 178.95 bi | | | |
| Bradesco | total_assets | consolidated | 2,330.33 bi | | | |
| Banco do Brasil | net_income | consolidated | 16.78 bi | | | |
| Banco do Brasil | equity | consolidated | 193.57 bi | | | |
| Banco do Brasil | total_assets | consolidated | 2,455.14 bi | | | |
| Santander Brasil | net_income | consolidated | 12.97 bi | | | |
| Santander Brasil | equity | consolidated | 126.55 bi | | | |
| Santander Brasil | total_assets | consolidated | 1,270.03 bi | | | |
| BTG Pactual | net_income | consolidated | 16.66 bi | | | |
| BTG Pactual | equity | consolidated | 80.29 bi | | | |
| BTG Pactual | total_assets | consolidated | 809.30 bi | | | |
| Petrobras | net_income | consolidated | 110.61 bi | | | |
| Petrobras | equity | consolidated | 417.59 bi | | | |
| Petrobras | total_assets | consolidated | 1,223.39 bi | | | |
| Vale | net_income | consolidated | 11.81 bi | | | |
| Vale | equity | consolidated | 188.93 bi | | | |
| Vale | total_assets | consolidated | 476.09 bi | | | |
| Ambev | net_income | consolidated | 15.99 bi | | | |
| Ambev | equity | consolidated | 88.77 bi | | | |
| Ambev | total_assets | consolidated | 145.09 bi | | | |
| WEG | net_income | consolidated | 6.78 bi | | | |
| WEG | equity | consolidated | 18.55 bi | | | |
| WEG | total_assets | consolidated | 42.65 bi | | | |
| Telefônica Brasil | net_income | consolidated | 6.18 bi | | | |
| Telefônica Brasil | equity | consolidated | 69.00 bi | | | |
| Telefônica Brasil | total_assets | consolidated | 128.07 bi | | | |
