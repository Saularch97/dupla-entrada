# BM25 against ts_rank_cd, dev (39 content questions)

## Lexical alone, no filter

| search | hit@1 | hit@5 | hit@20 | MRR | ms/question |
|---|---|---|---|---|---|
| ts_rank any | 0.0% | 15.4% | 23.1% | 0.050 | 651 |
| ts_rank all | 7.7% | 15.4% | 15.4% | 0.103 | 1 |
| bm25 | 30.8% | 51.3% | 66.7% | 0.414 | 2297 |

## hybrid, no filter

| lexical side | hit@1 | hit@5 | hit@20 | MRR | ms/question |
|---|---|---|---|---|---|
| current: any + all, w 0.5 | 38.5% | 76.9% | 82.1% | 0.554 | 837 |
| bm25, w 0.5 | 35.9% | 71.8% | 87.2% | 0.505 | 2475 |
| bm25, w 1 | 38.5% | 66.7% | 87.2% | 0.527 | 2444 |
| bm25 + all, w 0.5 | 38.5% | 66.7% | 84.6% | 0.522 | 2586 |

## hybrid + rerank, no filter

| lexical side | hit@1 | hit@5 | hit@20 | MRR | ms/question |
|---|---|---|---|---|---|
| current: any + all, w 0.5 | 46.2% | 82.1% | 82.1% | 0.623 | 1521 |
| bm25, w 0.5 | 46.2% | 87.2% | 87.2% | 0.648 | 2714 |
| bm25, w 1 | 46.2% | 87.2% | 87.2% | 0.648 | 2900 |
| bm25 + all, w 0.5 | 46.2% | 84.6% | 84.6% | 0.640 | 2440 |

## Lexical alone, company filter

| search | hit@1 | hit@5 | hit@20 | MRR | ms/question |
|---|---|---|---|---|---|
| ts_rank any | 2.6% | 20.5% | 56.4% | 0.126 | 93 |
| ts_rank all | 7.7% | 15.4% | 15.4% | 0.103 | 1 |
| bm25 | 35.9% | 61.5% | 79.5% | 0.475 | 207 |

## hybrid, company filter

| lexical side | hit@1 | hit@5 | hit@20 | MRR | ms/question |
|---|---|---|---|---|---|
| current: any + all, w 0.5 | 35.9% | 69.2% | 87.2% | 0.518 | 137 |
| bm25, w 0.5 | 35.9% | 74.4% | 89.7% | 0.521 | 250 |
| bm25, w 1 | 41.0% | 76.9% | 87.2% | 0.553 | 262 |
| bm25 + all, w 0.5 | 38.5% | 71.8% | 87.2% | 0.539 | 265 |

## hybrid + rerank, company filter

| lexical side | hit@1 | hit@5 | hit@20 | MRR | ms/question |
|---|---|---|---|---|---|
| current: any + all, w 0.5 | 46.2% | 84.6% | 87.2% | 0.647 | 368 |
| bm25, w 0.5 | 46.2% | 87.2% | 89.7% | 0.660 | 407 |
| bm25, w 1 | 43.6% | 84.6% | 87.2% | 0.635 | 364 |
| bm25 + all, w 0.5 | 46.2% | 84.6% | 87.2% | 0.652 | 264 |

## Exact terms (10 queries): relevant chunks in the lexical top 5

A regex proxy that favours exact terms by construction.

| query | ts_rank any | ts_rank all | bm25 |
|---|---|---|---|
| JCP | 5/5 | 5/5 | 5/5 |
| CBIOs | 5/5 | 5/5 | 5/5 |
| ESG | 5/5 | 5/5 | 5/5 |
| Novonor | 5/5 | 5/5 | 5/5 |
| Jalles Machado | 5/5 | 5/5 | 5/5 |
| Resolução CVM 44 | 0/5 | 5/5 | 3/5 |
| Lei 6.404 | 5/5 | 5/5 | 5/5 |
| pagamento de proventos aos acionistas | 5/5 | 5/5 | 5/5 |
| o diretor pediu demissão | 1/5 | 0/5 | 5/5 |
| a empresa vai devolver dinheiro aos acionistas comprando as próprias ações | 0/5 | 0/5 | 1/5 |
| **total** | **36/50** | **40/50** | **44/50** |

Fonte: CVM
