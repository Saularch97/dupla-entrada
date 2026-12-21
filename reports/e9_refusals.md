# E9 refusals (dev), model `gpt-4.1-mini`

- correct refusals: **29/30** (97%), target >= 95%
- same reason as labelled: 25/30
- wrongful refusals on in-scope look-alikes: **0/30** (0%), target <= 5%

## Misses

### o13 Qual o patrimônio líquido da Tesla?
expected refuse, got status inconclusive reason None

Não consegui obter o que foi pedido:
- nenhum dado encontrado.

Fonte: CVM


## Reading (written by Claude)

- Label correction after the first run: o14 was "Qual a receita da Embraer em 2025?", labelled outside the universe by mistake (Embraer is a CVM filer with a DFP, so answering is correct). Replaced by a Toyota question. This was a label bug, not tuning: no prompt, threshold or rule changed. Previous result: 28/30 (93%).
- Result now: 29/30 (97%) on a single dev run; labels written by Claude.
- Remaining miss, o13 "Tesla": a real weakness, not a label error. The resolver matches an inactive securitiser called "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS" and the answer is "no data found" (status inconclusive) instead of saying that it is not the car maker. Fix is app code, proposed to Saulo and not applied.
- "Same reason as labelled" fell from 27 to 25 between runs with no code change: the LLM is not deterministic, so treat one run as noisy.
