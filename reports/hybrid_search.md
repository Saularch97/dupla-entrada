# Hybrid search checks (F2-08)

## Python RRF vs one SQL query (20 queries, top-10, same ids and scores)

| case | identical |
|---|---|
| no filter | 20/20 |
| company filter | 20/20 |

| implementation | mean ms | median ms | max ms |
|---|---|---|---|
| python | 295 | 158 | 1363 |
| sql | 170 | 107 | 670 |

## Selective filter: a company the query is not about, vector search for top-10

| `hnsw.iterative_scan` | mean rows returned | queries with fewer than 10 |
|---|---|---|
| off | 3.9 | 14/20 |
| on | 10.0 | 0/20 |
