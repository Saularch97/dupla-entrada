# Frozen test: why it changed (53 questions), model `gpt-4.1-mini`

| group | questions | right direction | opposite | quarter as cause (judge) | cites a document | says it is not explained | answered |
|---|---|---|---|---|---|---|---|
| net_income 2024 | 29 | 29 | 0 | 2 | 28 | 12 | 29 |
| net_income 2025 | 1 | 1 | 0 | 0 | 1 | 0 | 1 |
| revenue 2025 | 23 | 23 | 0 | 2 | 21 | 7 | 23 |

Direction not right: none

Quarter as cause: 17671-2025-revenue, 3980-2025-revenue, 9512-2024-net_income, 14311-2024-net_income

## Reading (written by Claude, 2027-01-01): annual results searched first, decision 69

| one run on each code | before (`0bed2cd`) | after (`6e00d64`) |
|---|---|---|
| right direction | 53/53 | 53/53 |
| says the documents do not explain the change | 28/53 | 19/53 |
| cites a document | 46/53 | 50/53 |
| a quarter given as the cause of the year (judge) | 3/53 | 4/53 |

- The code was committed before the run and the answers were not read. This is the second time the frozen questions are used (first: `e7_change_test.md`, decision 68); only counts and case ids were seen.
- 3 and 4 are the same within the noise of the judge (it misses 2 of 8 real cases and raises false alarms).
- **Not measured: whether the extra causes are right.** Fewer "not explained" is better only if the causes are true. On dev, the judge found no unsupported cause in the 30 mixed answers, but it compares an answer with its passages and would not notice a passage about another company.
- **This set is spent:** two uses, and the code changed after this run (review of PR #17). It must not drive further tuning. The final code is measured on a new set: `e7_change_test_2.md`.
- Source: CVM.
