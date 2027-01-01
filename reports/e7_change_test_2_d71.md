# Frozen test: why it changed (45 questions), model `gpt-4.1-mini`

| group | questions | right direction | opposite | quarter as cause (judge) | cites a document | says it is not explained | answered |
|---|---|---|---|---|---|---|---|
| gross_debt 2025 | 22 | 22 | 0 | 0 | 17 | 15 | 22 |
| revenue 2024 | 23 | 23 | 0 | 0 | 22 | 8 | 23 |

Direction not right: none

Quarter as cause: none

## Reading (written by Claude, 2027-01-01): decision 71, second run of this set

| gross debt 2025, 22 questions | before (`59cd2b1`) | after (`63b7c52`) |
|---|---|---|
| right direction | 22 | 22 |
| says the documents do not explain the change | 15 | 15 |
| cites a document | 16 | 17 |

- **The search for the debt section did not help here.** On dev (debt of 2024) documents were cited in 17 answers instead of 13. What the answers gain is the sentence from the balance sheet, which this table does not count.
- Revenue 2024: 8 of 23 "not explained" (7 before): noise, one run each.
- The code was committed before the run and the answers were not read. The set is spent for debt and must not drive further tuning.
- Source: CVM.
