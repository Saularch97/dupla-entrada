# E6 retrieval eval: summary (F2-10)

Pipeline measured: company/category/date filter -> hybrid (vector + lexical `any` + `all`, lexical weight
0.5, RRF k=60) top 20 -> `rerank-2.5` -> top 5. Details: `e6_dev.md`, `e6_test.md` (reported once),
`e6_tune_lexical.md`, `e6_tune_fusion.md`, `e6_chunk_variants.md`.
These numbers predate BM25, now the default sparse search (decision 58, `bm25_comparison.md`).

| question set | what | no filter | filtered | rerank filtered |
|---|---|---|---|---|
| metadata, dev (80) hit@5 | catalog ground truth | 48.8% | 100% | 100% |
| metadata, **test** (20) hit@5 | catalog ground truth | 40.0% | 100% | 100% |
| content, dev (39) passage hit@5 | vector alone, company filter | 71.8% | 71.8% | 84.6% (answer, lenient: 89.7%) |
| content, **test** (21) passage hit@5 | vector alone, company filter | 61.9% | 66.7% | 76.2% (answer, lenient: 90.5%) |

1. The metadata target (hit@5 >= 90%) is met, but by construction: with the filter every returned chunk belongs to the right set. The number that matters is the unfiltered one (40-49%): without the filter the pipeline cannot answer "fatos relevantes da X em março".
2. Hybrid without the reranker is **worse** than vector alone on content questions (test: 52.4% against 66.7%): RRF gives a weak lexical list the same voice as a good vector list. The reranker repairs it (76.2%), so the reranker, not the lexical half, is what pays on long questions. Lexical earns its place on short exact terms (49/50 against 44/50 for vector + rerank).
3. Chunk size matters, structure and overlap do not (mini-corpus, 39 dev questions, 1 question = 2.6 points): chunks of about 200-250 tokens lose about 8 points of hit@5 after reranking; 375-490 tokens are equivalent, and article/paragraph chunking is not better than a fixed window, nor overlap 75 better than 0.
4. Of the remaining misses, most are not ranking errors: duplicated documents (4 identical Gerdau bylaws), answers inside tables or infographics, and Portuguese questions over an English release (MRV). The strict label undercounts: the lenient "answer" metric is 90.5% on test.
5. The content sets are small (21 test questions, 7 documents, written by Claude from the documents' first pages, not by Saulo) and the test set has one more weakness: a one-question change is 4.8 points. Treat differences under 5-8 points as noise.
