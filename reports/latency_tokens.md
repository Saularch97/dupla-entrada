# Latency and tokens per question type, model `gpt-4.1-mini`

30 questions, one fresh thread each, after a warm-up call; Langfuse tracing off.

| type | n | p50 s | p95 s | input tokens (mean) | output tokens (mean) |
|---|---|---|---|---|---|
| numeric | 8 | 3.7 | 4.7 | 1465 | 124 |
| textual | 8 | 5.5 | 8.9 | 3939 | 300 |
| mixed | 8 | 6.2 | 9.5 | 5316 | 382 |
| refusal | 6 | 1.0 | 1.0 | 418 | 28 |

## Where the time goes (all questions)

| node | seconds | share |
|---|---|---|
| synthesize | 74.4 | 56% |
| classify | 30.4 | 23% |
| plan_metrics | 15.0 | 11% |
| textual_branch | 11.6 | 9% |
| resolve_company | 0.3 | 0% |
| get_metric | 0.2 | 0% |
| start_turn | 0.1 | 0% |
| respond | 0.0 | 0% |
| verify | 0.0 | 0% |
| align_1 | 0.0 | 0% |
| route | 0.0 | 0% |
| refuse | 0.0 | 0% |
| align_2 | 0.0 | 0% |
| sanity_check | 0.0 | 0% |
