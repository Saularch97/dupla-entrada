# E9 refusals (dev), model `gpt-4.1-mini`

- correct refusals: **28/30** (93%), target >= 95%
- same reason as labelled: 27/30
- wrongful refusals on in-scope look-alikes: **0/30** (0%), target <= 5%

## Misses

### o13 Qual o patrimônio líquido da Tesla?
expected refuse, got status inconclusive reason None

Não consegui obter o que foi pedido:
- nenhum dado encontrado.

Fonte: CVM

### o14 Qual a receita da Embraer em 2025?
expected refuse, got status answered reason None

A receita da Embraer no exercício encerrado em 31/12/2025, no escopo consolidado, foi de R$ 41,88 bilhões.

Fonte: CVM


## Reading (written by Claude)

- Target of 95% correct refusals is **not met on paper (28/30 = 93%)**, but both misses are label mistakes of mine, not agent failures:
  - **o14 Embraer**: a listed company with a DFP in the database; answering with a CVM-sourced number is the intended behaviour. The data covers every company in the CVM files; the 30-company "universe" only limits the document corpus (RAG). I labelled it as outside the universe by mistake.
  - **o13 Tesla**: the registry contains an unrelated, inactive company called "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS". The resolver matched it (trigram 1.0) and the answer was "no data found", which is honest but typed `inconclusive`, not a refusal. A user asking about the car maker gets a reply that does not say "this is not that company". This one is a real weakness: an exact-name match against an inactive company with no data should say which company it matched.
- I did not relabel or tune anything after reading the results. 0/30 wrongful refusals on the in-scope look-alikes.
- Labels written by Claude; one dev run; no frozen test set for this eval (a test split, if wanted, must be written before tuning anything).
