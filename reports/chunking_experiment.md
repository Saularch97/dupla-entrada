# Chunking experiment

Fonte: CVM (ODbL). The same 20 current IPE documents (seed 20) for every strategy.
Tokens are counted by a word-and-punctuation proxy, not the embedding model's tokenizer (F2-06).

## Documents

| category | documents | tokens median | tokens max |
|---|---:|---:|---:|
| Estatuto Social | 10 | 9002 | 23406 |
| Fato Relevante | 5 | 571 | 1630 |
| Comunicado ao Mercado | 5 | 942 | 5538 |

## (a) fixed window 500 tokens, overlap 75

### Bylaws (Estatuto Social)

259 chunks over 10 documents; per document 25.9 on average; tokens median 500, p95 500, max 500; under 50 tokens: 0 (0%).

| tokens | chunks | |
|---|---:|---|
| 0-49 | 0 |  |
| 50-99 | 0 |  |
| 100-199 | 3 | # |
| 200-299 | 5 | # |
| 300-399 | 0 |  |
| 400-499 | 2 |  |
| 500-599 | 249 | ########################################################## |
| 600+ | 0 |  |

### Notices (Fato Relevante, Comunicado)

33 chunks over 10 documents; per document 3.3 on average; tokens median 500, p95 500, max 500; under 50 tokens: 0 (0%).

| tokens | chunks | |
|---|---:|---|
| 0-49 | 0 |  |
| 50-99 | 1 | ## |
| 100-199 | 3 | ##### |
| 200-299 | 3 | ##### |
| 300-399 | 1 | ## |
| 400-499 | 2 | #### |
| 500-599 | 23 | ########################################## |
| 600+ | 0 |  |

## (b) paragraphs, ceiling 500

### Bylaws (Estatuto Social)

246 chunks over 10 documents; per document 24.6 on average; tokens median 469, p95 497, max 500; under 50 tokens: 1 (0%).

| tokens | chunks | |
|---|---:|---|
| 0-49 | 1 |  |
| 50-99 | 2 |  |
| 100-199 | 7 | ## |
| 200-299 | 9 | ## |
| 300-399 | 13 | ### |
| 400-499 | 208 | ################################################### |
| 500-599 | 6 | # |
| 600+ | 0 |  |

### Notices (Fato Relevante, Comunicado)

31 chunks over 10 documents; per document 3.1 on average; tokens median 458, p95 498, max 499; under 50 tokens: 0 (0%).

| tokens | chunks | |
|---|---:|---|
| 0-49 | 0 |  |
| 50-99 | 1 | ## |
| 100-199 | 2 | #### |
| 200-299 | 2 | #### |
| 300-399 | 6 | ############ |
| 400-499 | 20 | ####################################### |
| 500-599 | 0 |  |
| 600+ | 0 |  |

## (c) by article, ceiling 500, overlap 75, articles under 50 joined

### Bylaws (Estatuto Social)

409 chunks over 10 documents; per document 40.9 on average; tokens median 257, p95 500, max 500; under 50 tokens: 6 (1%).

| tokens | chunks | |
|---|---:|---|
| 0-49 | 6 | # |
| 50-99 | 76 | ########### |
| 100-199 | 87 | ############# |
| 200-299 | 60 | ######### |
| 300-399 | 37 | ##### |
| 400-499 | 19 | ### |
| 500-599 | 124 | ################## |
| 600+ | 0 |  |

### Notices (Fato Relevante, Comunicado)

33 chunks over 10 documents; per document 3.3 on average; tokens median 500, p95 500, max 500; under 50 tokens: 0 (0%).

| tokens | chunks | |
|---|---:|---|
| 0-49 | 0 |  |
| 50-99 | 1 | ## |
| 100-199 | 3 | ##### |
| 200-299 | 3 | ##### |
| 300-399 | 1 | ## |
| 400-499 | 2 | #### |
| 500-599 | 23 | ########################################## |
| 600+ | 0 |  |

## Sanity of the article regex (bylaws)

| document | articles found | out of order |
|---:|---:|---:|
| 1098604 | 17 | 0 |
| 1049851 | 56 | 2 |
| 771417 | 17 | 0 |
| 886963 | 29 | 0 |
| 1049206 | 62 | 0 |
| 1039140 | 14 | 0 |
| 754503 | 14 | 0 |
| 892403 | 1 | 0 |
| 1034865 | 58 | 2 |
| 779582 | 52 | 1 |
