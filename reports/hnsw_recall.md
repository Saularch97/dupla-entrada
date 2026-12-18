# HNSW recall vs exact search (F2-06)

Fonte: CVM (ODbL). 50 pt-BR queries, 74711 chunks, `voyage-4` (1024 dim), index `hnsw (m=16, ef_construction=64)`, top-10.

| ef_search | mean recall@10 | min recall@10 | mean ms/query |
|---:|---:|---:|---:|
| exact scan | 1.000 | 1.000 | 118.9 |
| 10 | 0.802 | 0.00 | 1.0 |
| 20 | 0.864 | 0.00 | 0.7 |
| 40 | 0.948 | 0.30 | 0.9 |
| 100 | 0.972 | 0.30 | 1.7 |
| 200 | 0.996 | 0.90 | 2.7 |

EXPLAIN ANALYZE of the first query (ef_search = 40):

```
Limit  (cost=2679.37..2727.06 rows=10 width=41) (actual time=1.117..1.195 rows=10 loops=1)
  Buffers: shared hit=151 read=428
  ->  Index Scan using chunk_embedding_hnsw on chunk  (cost=2679.37..358600.62 rows=74631 width=41) (actual time=1.116..1.193 rows=10 loops=1)
        Order By: (embedding <=> '[...]'::vector)
        Filter: (embedding IS NOT NULL)
        Buffers: shared hit=151 read=428
Planning:
  Buffers: shared hit=1
Planning Time: 0.052 ms
Execution Time: 1.212 ms
```
