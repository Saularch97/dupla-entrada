# E5 auditor's opinion, dev (F2-11)

72 cases ({'unqualified': 48, 'qualified': 15, 'disclaimer': 7, 'adverse': 2}). Class from SQL (`TP_RELAT_AUD`), golden from the raw CSV.

- **Class correct: 72/72** (target 100%)
- Unknown company -> `CompanyNotFound`; year without report -> `PeriodNotFound` (explicit errors)
- Citations, 24 modified opinions, top 3 passages each (automatic checks):
  - right report: 24/24
  - basis section (reports that have one): 24/24
  - text says it is a modification: 21/24
  - 12/24 modified reports have no basis section (sectioner fallback): searched over the whole report
