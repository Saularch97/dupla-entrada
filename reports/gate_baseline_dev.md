# Classify on the hard dev set (54 questions), LLM `gpt-4.1-mini`

| option | accuracy | false refusals | refusal recall | p50 | p95 |
|---|---|---|---|---|---|
| LLM only | 96.3% | 0 | 100.0% | 1.31 s | 2.77 s |

## Correct intent by category

| category | n | LLM only |
|---|---|---|
| typo | 10 | 10/10 |
| looks_out_of_scope | 12 | 11/12 |
| disguised_out_of_scope | 12 | 12/12 |
| mixed_subtle | 6 | 6/6 |
| company_list | 6 | 6/6 |
| follow_up | 8 | 7/8 |

## Wrong: LLM only

- h21 (looks_out_of_scope) expected textual, got mixed: A Ambev aprovou juros sobre capital próprio? Qual o valor por ação?
- h49 (follow_up) expected mixed, got textual: e por quê?
