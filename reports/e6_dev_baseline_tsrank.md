# E6 retrieval eval, dev (F2-10)

## Metadata questions (80)

Target (initial): hit@5 >= 90% with the filter. Relevant = a chunk of any catalog
document of that company, category and month; precision@5 = share of the top 5 that is.

| system | hit@5 | precision@5 |
|---|---|---|
| hybrid, no filter | 48.8% | 15.8% |
| hybrid, filtered | 100.0% | 100.0% |
| hybrid + rerank, filtered | 100.0% | 100.0% |

## Content questions (39, 13 documents)

Passage = right document and a chunk that matches the answer pattern. Document = any chunk of the right document. Answer (lenient) = any chunk of the same company that contains the answer, even from a sibling document (e.g. an older bylaws version).

| system | company filter | passage hit@1 | passage hit@5 | passage hit@20 | MRR | document hit@5 | answer hit@5 | ms/question |
|---|---|---|---|---|---|---|---|---|
| vector | no | 33.3% | 71.8% | 84.6% | 0.511 | 79.5% | 79.5% | 55 |
| lexical | no | 0.0% | 15.4% | 23.1% | 0.050 | 23.1% | 17.9% | 642 |
| hybrid | no | 38.5% | 76.9% | 82.1% | 0.554 | 84.6% | 82.1% | 1168 |
| rerank | no | 46.2% | 82.1% | 82.1% | 0.623 | 89.7% | 84.6% | 1603 |
| vector_rerank | no | 46.2% | 84.6% | 84.6% | 0.635 | 92.3% | 87.2% | 125 |
| vector | yes | 33.3% | 71.8% | 87.2% | 0.513 | 82.1% | 79.5% | 14 |
| lexical | yes | 2.6% | 20.5% | 56.4% | 0.126 | 33.3% | 25.6% | 104 |
| hybrid | yes | 35.9% | 69.2% | 87.2% | 0.518 | 76.9% | 74.4% | 162 |
| rerank | yes | 46.2% | 84.6% | 87.2% | 0.647 | 89.7% | 89.7% | 405 |
| vector_rerank | yes | 46.2% | 84.6% | 87.2% | 0.647 | 89.7% | 94.9% | 147 |
