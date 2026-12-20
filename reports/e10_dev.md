# E10 dev, model `gpt-4.1-mini`

## Prompt v1

routing accuracy **100.0%** (56/56)

| expected \ predicted | numeric | textual | mixed | out_of_scope |
|---|---|---|---|---|
| numeric | 15 | 0 | 0 | 0 |
| textual | 0 | 12 | 0 | 0 |
| mixed | 0 | 0 | 12 | 0 |
| out_of_scope | 0 | 0 | 0 | 17 |

refusal reason correct: 15/17; fiscal years extracted exactly: 38/39

## Prompt v2

routing accuracy **98.2%** (55/56)

| expected \ predicted | numeric | textual | mixed | out_of_scope |
|---|---|---|---|---|
| numeric | 15 | 0 | 0 | 0 |
| textual | 0 | 12 | 0 | 0 |
| mixed | 0 | 1 | 11 | 0 |
| out_of_scope | 0 | 0 | 0 | 17 |

refusal reason correct: 17/17; fiscal years extracted exactly: 37/39

Wrong:

- r46 expected mixed, got textual: O que explica a variação do lucro líquido da Vale em 2024?

