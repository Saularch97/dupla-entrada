# E6 fusion weight tuning on dev (F2-10)

39 dev content questions (passage-level), production index. `exact` = relevant chunks in the top 5 of the 10 short exact-term queries (max 50). Lexical mode: `all`. Weight = weight of the lexical ranking, vector = 1.

| system | lexical weight | filter | hit@1 | hit@5 | hit@20 | MRR | exact |
|---|---|---|---|---|---|---|---|
| vector | - | no | 33.3% | 71.8% | 84.6% | 0.511 | 39 |
| vector | - | yes | 33.3% | 71.8% | 87.2% | 0.513 | 39 |
| vector_rerank | - | no | 43.6% | 84.6% | 84.6% | 0.623 | 44 |
| vector_rerank | - | yes | 43.6% | 84.6% | 87.2% | 0.635 | 44 |
| hybrid | 1.0 | no | 28.2% | 66.7% | 82.1% | 0.448 | 44 |
| hybrid | 1.0 | yes | 25.6% | 69.2% | 84.6% | 0.444 | 44 |
| hybrid | 0.5 | no | 38.5% | 76.9% | 82.1% | 0.554 | 45 |
| hybrid | 0.5 | yes | 35.9% | 69.2% | 87.2% | 0.518 | 45 |
| hybrid | 0.25 | no | 38.5% | 79.5% | 84.6% | 0.560 | 41 |
| hybrid | 0.25 | yes | 41.0% | 76.9% | 87.2% | 0.563 | 41 |
| hybrid | 0.1 | no | 41.0% | 76.9% | 84.6% | 0.582 | 40 |
| hybrid | 0.1 | yes | 46.2% | 76.9% | 87.2% | 0.605 | 40 |
| rerank | 1.0 | no | 43.6% | 82.1% | 82.1% | 0.612 | 49 |
| rerank | 1.0 | yes | 46.2% | 84.6% | 84.6% | 0.635 | 49 |
| rerank | 0.5 | no | 43.6% | 82.1% | 82.1% | 0.610 | 49 |
| rerank | 0.5 | yes | 43.6% | 84.6% | 87.2% | 0.635 | 49 |
| rerank | 0.25 | no | 43.6% | 84.6% | 84.6% | 0.616 | 44 |
| rerank | 0.25 | yes | 43.6% | 84.6% | 87.2% | 0.628 | 44 |
| rerank | 0.1 | no | 43.6% | 84.6% | 84.6% | 0.623 | 44 |
| rerank | 0.1 | yes | 43.6% | 84.6% | 87.2% | 0.635 | 44 |
