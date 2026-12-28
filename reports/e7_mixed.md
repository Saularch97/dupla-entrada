# Mixed questions (dev, 30), model `gpt-4.1-mini`

| check | passed |
|---|---|
| paused to ask which company (resumed with the first option) | 1/30 |
| status answered | 30/30 |
| cites a verified number | 30/30 |
| cites a document | 30/30 |
| no unsupported cause (judge) | 30/30 |
| **all three** | **30/30** |

## Cases that failed a check


## Reading (written by Claude, 2026-12-28)

| run | code | all three |
|---|---|---|
| before the fixes | "only what was asked" prompt | 26/30 |
| 1 | date, "O,76", number-first and cut-off 0.65 fixes | 30/30 |
| 2 | same | 28/30 (two answers gave causes no passage states) |
| 3, 4 | plus the tighter causality rule | 30/30, 30/30 |

- These 30 dev questions were used to find and fix the failures, so 30/30 shows the known cases are fixed. It does not estimate quality on new questions, and there is no frozen test for this eval.
- Temperature 0 does not make the model deterministic: a later run can score below 30.
- The causality judge is from the same model family as the generator, so it is not independent.
