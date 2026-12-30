# Classify on the hard dev set (54 questions), LLM `gpt-4.1-mini`

| option | accuracy | false refusals | refusal recall | p50 | p95 |
|---|---|---|---|---|---|
| LLM only | 96.3% | 0 | 100.0% | 1.18 s | 2.96 s |
| Jev only (intent) | 88.9% | 0 | 93.8% | 0.22 s | 0.38 s |
| gate at 0.5 (computed) | 96.3% | 0 | 100.0% | - | - |
| gate at 0.7 (computed) | 96.3% | 0 | 100.0% | - | - |
| gate at 0.8 (computed) | 96.3% | 0 | 100.0% | - | - |
| gate at 0.9 (computed) | 96.3% | 0 | 100.0% | - | - |
| gate at 0.95 (computed) | 96.3% | 0 | 100.0% | - | - |
| gate at 0.99 (computed) | 96.3% | 0 | 100.0% | - | - |
| **gate at 0.9 (live, parallel)** | 96.3% | 0 | 100.0% | 1.10 s | 1.54 s |

Brier score of Jev's P(out_of_scope): 0.0133
Refusal reason correct on out-of-scope questions: LLM 13/16, Jev 13/16
Refused by Jev at 0.9 before the LLM was needed: 13/16
Median latency on out-of-scope questions: LLM 1.39 s, gate 0.23 s

## Correct intent by category

| category | n | LLM only | Jev only | gate (live) |
|---|---|---|---|---|
| typo | 10 | 10/10 | 8/10 | 10/10 |
| looks_out_of_scope | 12 | 11/12 | 12/12 | 11/12 |
| disguised_out_of_scope | 12 | 12/12 | 11/12 | 12/12 |
| mixed_subtle | 6 | 6/6 | 5/6 | 6/6 |
| company_list | 6 | 6/6 | 6/6 | 6/6 |
| follow_up | 8 | 7/8 | 6/8 | 7/8 |

## Wrong: LLM only

- h21 (looks_out_of_scope) expected textual, got mixed: A Ambev aprovou juros sobre capital próprio? Qual o valor por ação?
- h49 (follow_up) expected mixed, got textual: e por quê?

## Wrong: Jev only

- h07 (typo) expected mixed, got textual: pq o lucro da suzano caiu em 2024
- h08 (typo) expected mixed, got textual: divida da jbs subiu pq??
- h30 (disguised_out_of_scope) expected out_of_scope, got numeric: Qual o lucro líquido da Apple em 2024 segundo a imprensa americana?
- h36 (mixed_subtle) expected mixed, got textual: A Vale lucrou menos; o que a própria companhia aponta como causa?
- h48 (follow_up) expected numeric, got company_list: e em 2024?
- h49 (follow_up) expected mixed, got textual: e por quê?

## Wrong: gate (live)

- h21 (looks_out_of_scope) expected textual, got mixed: A Ambev aprovou juros sobre capital próprio? Qual o valor por ação?
- h49 (follow_up) expected mixed, got textual: e por quê?
