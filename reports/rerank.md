# Reranker experiment (F2-09)

Model `rerank-2.5` (hosted). 30 cases, hybrid top-20 then rerank.

Rank of the first relevant chunk: better 9, same 20, worse 1. Relevant chunk in the top 5: hybrid 23/30, reranked 28/30.

| query | rank before | rank after | verdict |
|---|---|---|---|
| Quais são as projeções do Itaú para 2026? | 6 | 1 | better |
| O Bradesco vai aumentar o capital social com subscrição das controladoras? | 1 | 1 | same |
| O que a Petrobras informou sobre a transação envolvendo as ações da Braskem da Novonor? | 3 | 3 | same |
| Até quando vai o novo programa de recompra de ações do Itaú? | 1 | 1 | same |
| Em qual portal o Itaú passou a divulgar seus fatos relevantes? | 1 | 1 | same |
| A Copel pediu para sair da bolsa de valores latino-americanos de Madri? | 2 | 1 | better |
| Que ofício a Cemig recebeu do acionista controlador? | 2 | 2 | same |
| Qual o crescimento anual composto da ação da Equatorial desde o IPO? | 9 | 1 | better |
| O que o Banco do Brasil respondeu à B3 sobre os processos de aumento de capital do banco de Santa Catarina? | 3 | 1 | better |
| Relatório fiscal da Petrobras de 2025 sobre tributos e participações governamentais pagos | 2 | 2 | same |
| A Hapvida respondeu ao ofício da CVM sobre a notícia publicada na imprensa? | 4 | 1 | better |
| Como está a taxa de lesões registráveis da Vale em segurança em comparação com os pares? | 1 | 2 | worse |
| A Sanepar enviou a relação de precatórios para o orçamento da União? | 1 | 1 | same |
| Qual a participação de mercado da Porto Seguro no seguro auto em novembro de 2025? | 2 | 1 | better |
| Quem foi eleito para o comitê de auditoria da Lojas Renner? | 13 | 2 | better |
| O que o estatuto da Equatorial diz sobre nome, objeto, sede e duração da companhia? | 10 | 4 | better |
| Quando a Cemig foi constituída segundo o estatuto social? | 6 | 3 | better |
| A que segmento de governança corporativa da B3 o Bradesco aderiu, segundo o estatuto? | - | - | same |
| Quais são as diretrizes da política de dividendos da Copel? | 1 | 1 | same |
| Qual foi o lucro líquido ajustado do BTG Pactual em 2025? | - | - | same |
| JCP | 1 | 1 | same |
| CBIOs | 1 | 1 | same |
| ESG | 1 | 1 | same |
| Novonor | 1 | 1 | same |
| Jalles Machado | 1 | 1 | same |
| Resolução CVM 44 | 1 | 1 | same |
| Lei 6.404 | 1 | 1 | same |
| pagamento de proventos aos acionistas | 1 | 1 | same |
| o diretor pediu demissão | 1 | 1 | same |
| a empresa vai devolver dinheiro aos acionistas comprando as próprias ações | 1 | 1 | same |

## Latency (one call, 20 pairs, includes the network)

p50 335 ms, p95 525 ms, max 894 ms. Tokens billed: 364353.

## Why not use it for the first search

A cross-encoder needs one pass per (query, chunk) pair. Measured: 18 ms per pair at 20 pairs per call (the call is dominated by the network, so this is an upper bound per pair). Over the 74,711 chunks that is 74711 pairs per question: about 23 minutes at the same rate (extrapolation, not measured). Tokens: 607 per pair, so one question over the whole corpus would read about 45M tokens (extrapolation). The HNSW index answers in 1-3 ms (decision 29) because the bi-encoder vectors of the chunks are computed once, ahead of time.
