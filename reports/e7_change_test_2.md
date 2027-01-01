# Frozen test: why it changed (45 questions), model `gpt-4.1-mini`

| group | questions | right direction | opposite | quarter as cause (judge) | cites a document | says it is not explained | answered |
|---|---|---|---|---|---|---|---|
| gross_debt 2025 | 22 | 22 | 0 | 0 | 16 | 15 | 22 |
| revenue 2024 | 23 | 23 | 0 | 1 | 22 | 7 | 23 |

Direction not right: none

Quarter as cause: 15253-2024-revenue

## Reading (written by Claude, 2027-01-01): a second frozen set, decision 69

| 45 new questions, one run on each code | before (`0bed2cd`) | after (`59cd2b1`) |
|---|---|---|
| right direction | 45/45 | 45/45 |
| says the documents do not explain the change | 29/45 | 22/45 |
| cites a document | 33/45 | 38/45 |
| a quarter given as the cause of the year (judge) | 1/45 | 1/45 |

- Built because the first set had been used twice. These ask about revenue in 2024 and gross debt in 2025, never asked before; the companies are the same. The code was committed before the run and the answers were not read.
- Debt is explained less often (15 of 22 "not explained") than revenue (7 of 23).
- **Not measured: whether the causes given are right.** More causes is not the same as better answers.
- **This result must not drive further tuning.** One run each: a difference of one or two questions is noise.
- Source: CVM.
