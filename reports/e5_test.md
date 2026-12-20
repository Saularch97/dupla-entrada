# E5 auditor's opinion, test (F2-11)

19 cases ({'unqualified': 12, 'qualified': 5, 'disclaimer': 2, 'adverse': 0}). Class from SQL (`TP_RELAT_AUD`), golden from the raw CSV.

- **Class correct: 19/19** (target 100%)
- Unknown company -> `CompanyNotFound`; year without report -> `PeriodNotFound` (explicit errors)
- Citations, 7 modified opinions, top 3 passages each (automatic checks):
  - right report: 7/7
  - basis section (reports that have one): 7/7
  - text says it is a modification: 7/7
  - 2/7 modified reports have no basis section (sectioner fallback): searched over the whole report
