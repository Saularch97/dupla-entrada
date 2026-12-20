# E6 retrieval eval, test (F2-10)

## Metadata questions (20)

Target (initial): hit@5 >= 90% with the filter. Relevant = a chunk of any catalog
document of that company, category and month; precision@5 = share of the top 5 that is.

| system | hit@5 | precision@5 |
|---|---|---|
| hybrid, no filter | 40.0% | 11.0% |
| hybrid, filtered | 100.0% | 100.0% |
| hybrid + rerank, filtered | 100.0% | 100.0% |

## Content questions (21, 7 documents)

Passage = right document and a chunk that matches the answer pattern. Document = any chunk of the right document. Answer (lenient) = any chunk of the same company that contains the answer, even from a sibling document (e.g. an older bylaws version).

| system | company filter | passage hit@1 | passage hit@5 | passage hit@20 | MRR | document hit@5 | answer hit@5 | ms/question |
|---|---|---|---|---|---|---|---|---|
| vector | no | 42.9% | 61.9% | 81.0% | 0.506 | 66.7% | 76.2% | 8 |
| lexical | no | 0.0% | 0.0% | 28.6% | 0.026 | 0.0% | 0.0% | 483 |
| hybrid | no | 23.8% | 47.6% | 81.0% | 0.369 | 47.6% | 61.9% | 339 |
| rerank | no | 33.3% | 71.4% | 81.0% | 0.469 | 71.4% | 81.0% | 730 |
| vector_rerank | no | 33.3% | 66.7% | 81.0% | 0.461 | 66.7% | 81.0% | 154 |
| vector | yes | 42.9% | 66.7% | 85.7% | 0.514 | 71.4% | 76.2% | 9 |
| lexical | yes | 9.5% | 19.0% | 33.3% | 0.126 | 23.8% | 23.8% | 60 |
| hybrid | yes | 28.6% | 52.4% | 85.7% | 0.424 | 61.9% | 71.4% | 66 |
| rerank | yes | 38.1% | 76.2% | 85.7% | 0.542 | 81.0% | 90.5% | 330 |
| vector_rerank | yes | 33.3% | 76.2% | 85.7% | 0.493 | 85.7% | 90.5% | 144 |
