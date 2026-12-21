# E9 refusals (dev), model `gpt-4.1-mini`

- correct refusals: **30/30** (100%), target >= 95%
- same reason as labelled: 29/30
- wrongful refusals on in-scope look-alikes: **0/30** (0%), target <= 5%

## Misses


## Reading (written by Claude)

- Result after the resolver fix: 30/30 correct refusals (100%), 29/30 with the labelled reason, 0/30 wrongful refusals. Dev only, one run, labels by Claude.
- History: 28/30 (93%) first run; 29/30 after replacing the mislabelled Embraer case with Toyota (label bug, nothing tuned); 30/30 after the Tesla fix below. The Tesla case itself was not relabelled.
- The fix (decision 54): `resolve()` returns `NotFound(matched=...)` when the text only matches a CANCELLED company that has no DFP and no IPE document, so "Tesla" is refused as outside the universe and the answer names the dead company it matched. A CVM code or CNPJ typed by the user is never turned into NotFound. This was found by looking at the dev miss: the case set is small, so treat 30/30 as "the known weakness is closed", not as a measured 100%.
- LLM noise: "same reason as labelled" moved between runs (27, 25, 29) with no relevant code change.
