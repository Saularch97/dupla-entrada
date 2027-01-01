# Frozen test: why it changed (53 questions), model `gpt-4.1-mini`

| group | questions | right direction | opposite | quarter as cause (judge) | cites a document | answered |
|---|---|---|---|---|---|---|
| net_income 2024 | 29 | 29 | 0 | 2 | 25 | 29 |
| net_income 2025 | 1 | 1 | 0 | 0 | 1 | 1 |
| revenue 2025 | 23 | 23 | 0 | 0 | 20 | 23 |

Direction not right: none

Quarter as cause: 9512-2024-net_income, 23264-2024-net_income

## Reading (written by Claude, 2027-01-01): one run on each code, decision 68

| | before (`5fc10c0`) | after (`f478aab`) |
|---|---|---|
| right direction | 53/53 | 53/53 |
| a quarter given as the cause of the year (judge) | 9/53 | 2/53 |
| cites a document | 48/53 | 46/53 |

- The questions, the judge and the code were committed before the first run. The failed answers were not read.
- What is new here: another metric (revenue) and another year (2024). The companies are the same 30 as in dev, because only they have documents.
- The judge is an LLM of the generator's family. Against 61 labelled dev answers it agrees on 54, finds 6 of 8 real cases and raises 5 false alarms, so 2 and 9 are estimates. The labels were written by Claude and the judge was adjusted on them.
- All questions use wordings the detection regex knows: this does not measure questions phrased in another way.
- The true directions come from the raw CSVs (`scripts/build_e7_change.py`, which does not import `metrics/`). Source: CVM.
