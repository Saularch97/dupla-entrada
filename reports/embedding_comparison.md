# Embedding model comparison (F2-06)

Fonte: CVM (ODbL). 20 pt-BR dev queries (`golden/embedding_queries.json`), each with one
relevant document; corpus of 600 documents, 10418 chunks (ceiling 480 tokens).
A hit means the relevant document is among the top results (best chunk per document).

| model | dim | hit@1 | hit@5 | MRR | embed time | tokens billed |
|---|---:|---:|---:|---:|---:|---:|
| voyage-4 | 1024 | 80% | 95% | 0.882 | 199 s | 6,190,875 |
| voyage-4-large | 1024 | 80% | 95% | 0.881 | 91 s | 6,190,875 |

Rank of the relevant document per query (1 = first):

| query | voyage-4 | voyage-4-large |
|---|---:|---:|
| Quais são as projeções do Itaú para 2026? | 1 | 1 |
| O Bradesco vai aumentar o capital social com subscrição das controlado | 1 | 1 |
| O que a Petrobras informou sobre a transação envolvendo as ações da Br | 1 | 1 |
| Até quando vai o novo programa de recompra de ações do Itaú? | 1 | 1 |
| Em qual portal o Itaú passou a divulgar seus fatos relevantes? | 1 | 1 |
| A Copel pediu para sair da bolsa de valores latino-americanos de Madri | 1 | 1 |
| Que ofício a Cemig recebeu do acionista controlador? | 1 | 1 |
| Qual o crescimento anual composto da ação da Equatorial desde o IPO? | 2 | 1 |
| O que o Banco do Brasil respondeu à B3 sobre os processos de aumento d | 1 | 1 |
| Relatório fiscal da Petrobras de 2025 sobre tributos e participações g | 1 | 1 |
| A Hapvida respondeu ao ofício da CVM sobre a notícia publicada na impr | 2 | 2 |
| Como está a taxa de lesões registráveis da Vale em segurança em compar | 1 | 2 |
| A Sanepar enviou a relação de precatórios para o orçamento da União? | 1 | 1 |
| Qual a participação de mercado da Porto Seguro no seguro auto em novem | 1 | 1 |
| Quem foi eleito para o comitê de auditoria da Lojas Renner? | 1 | 1 |
| O que o estatuto da Equatorial diz sobre nome, objeto, sede e duração  | 1 | 1 |
| Quando a Cemig foi constituída segundo o estatuto social? | 2 | 2 |
| A que segmento de governança corporativa da B3 o Bradesco aderiu, segu | 7 | 9 |
| Quais são as diretrizes da política de dividendos da Copel? | 1 | 1 |
| Qual foi o lucro líquido ajustado do BTG Pactual em 2025? | 1 | 1 |
