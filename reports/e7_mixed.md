# Mixed questions (dev, 30), model `gpt-4.1-mini`

| check | passed |
|---|---|
| paused to ask which company (resumed with the first option) | 1/30 |
| status answered | 30/30 |
| cites a verified number | 30/30 |
| cites a document | 30/30 |
| no unsupported cause (judge) | 30/30 |
| **all three** | **30/30** |

## Direction of the change (net income 2025 vs 2024)

| questions | right | said the opposite | a quarter given as the cause of the year |
|---|---|---|---|
| why it changed, the companies above | 10/10 | 0 | 1 |
| why it changed, other companies | 18/18 | 0 | 0 |
| the question assumes the wrong direction | 10/10 | 0 | 0 |

## Cases that failed a check

### Por que o lucro líquido da Localiza mudou em 2025?
direction: expected up, stated up, quarter as cause True

O lucro líquido da Localiza aumentou de R$ 1,81 bilhões em 2024 para R$ 1,87 bilhões em 2025 no escopo consolidado. Esse aumento ocorreu apesar do impacto negativo do IPI Verde no montante de R$ 929 milhões (R$ 613 milhões após impostos) e da baixa do prejuízo fiscal da Locamerica no valor de R$ 937 milhões (não caixa). A receita líquida consolidada cresceu 12,1% em 2025, alcançando R$ 41,8 bilhões, e o EBITDA expandiu 15,4%, chegando a R$ 13,8 bilhões, refletindo recomposição de tarifas, ganhos de produtividade e gestão eficiente de custos. O EBIT consolidado subiu para R$ 7,8 bilhões em 2025, um avanço de 17,8% em relação a 2024. A gestão eficiente de receita e custos contribuiu para a ampliação da geração de caixa no negócio de aluguel, mesmo com a antecipação do pagamento de montadoras em cerca de R$ 2,2 bilhões no 4T25. Portanto, o lucro líquido aumentou devido à melhora operacional e financeira da companhia, compensando os efeitos fiscais mencionados [1][2][3][4][5].

Fonte: CVM


## Reading (written by Claude, 2027-01-01): annual results searched first (decision 69)

| 38 dev questions, one run each | before | after |
|---|---|---|
| right direction | 37/38 (one blocked by the verifier) | 38/38 |
| states a cause (sentences found by a regex) | 9 | 18 |
| cites no document | 10 | 1 |

- The tables above are this code: 30/30. These questions were used to develop the change, so 30/30 does not estimate new questions: see `reports/e7_change_test_2.md`.
- The one "quarter as cause" (Localiza) cites a 4Q payment when it speaks of cash, and gives the year's own figures as the cause: read as a false alarm of the judge.
- **An error found by reading, which no check caught:** Copel's fall was explained with the profit of its trading subsidiary (R$ 55.4 million; the group made R$ 2.69 billion). The name of the subsidiary was in a sentence about the quarter, which is removed. Passages whose stated profit is more than 10 times away from ours are now withheld.
- Suzano still has no explanation: in its annual filing the text explains the quarter, and the year is only in tables.
- Seen in Gerdau: the fall of the net income (69.2%) called a fall of the *adjusted* net income. The verifier checks the number, not its name.

## Reading (written by Claude, 2027-01-01): the 4th quarter inside annual filings (decision 68)

- Annual filings also report the 4th quarter. Sentences that speak only of a quarter are now removed before the model reads them. The tables above are this code.
- **Cost:** 28/30. Vale and Ambev cite nothing, because every passage found for them was about a quarter; the answer says the documents do not explain the change.
- **The judge changed too**, so its column cannot be compared with the older readings: it must now quote the words that blame a quarter, and the quote must name one. It accused answers that only said "the documents do not explain the year". Against 61 labelled dev answers (`golden/e7_quarter_judge_dev.jsonl`, labels by Claude): 45 agreements before, 54 after (one label was corrected in between).
- The remaining case is Bradesco: "the 4Q profit was R$ 6.5 bi, contributing to the annual profit".
- The two thresholds of the filter hardly matter on dev (40 annual passages): a minimum of 1 to 150 characters keeps the same 31 passages, and a page-mark limit of 80 to 200 gives the same text. Stopping the quarter at a blank line changed 19 passages and showed 4Q figures of Copel, Cemig and Vale without their quarter, so it was rejected.
- The frozen test for these questions is in `reports/e7_change_test.md`.

## Reading (written by Claude, 2027-01-01): quarter results withheld (decision 67)

| | before | filter (#13) | filter with the deadline rule (#14) |
|---|---|---|---|
| all three checks | 29/30 | 28/30 | 29/30 |
| cites a document | 29/30 | 28/30 | 29/30 |
| right direction | 38/38 | 38/38 | 38/38 |
| "a quarter given as the cause of the year" (judge) | 9 | 7 | 5 |
| states a cause and cites results from outside the year (counted by code, separate runs) | 8 | 0 | not counted |

- **The deadline rule did not cause the 28 to 29.** None of the local results documents is dated on a deadline day, so these questions get the same evidence. The Suzano question fails in some runs and not in others.

- **One failure is the filter's:** all the passages found for Ambev were results of a quarter. They are withheld, so the answer says the documents do not explain the change and cites nothing.
- **This does not show that "quarter as cause" is fixed.** The judge's count went from 2 to 9 across runs, so 9, 7 and 5 are within the noise. It also flags answers that only say the documents do not explain the year. The last row is zero because the filter forces it.
- Still possible: the annual filing also covers the 4th quarter, and a 4Q effect was given as the cause of the year for Telefônica.
- **Dev only.** The filter and the reminder were adjusted while looking at these questions, the judges are not calibrated and come from the generator's model family, and there is no frozen test.

## Reading (written by Claude, 2027-01-01): the direction check, before decision 67

| questions | before: right / opposite / quarter as cause | after |
|---|---|---|
| why it changed, the 10 companies | 2/10, 0, 3 | 10/10, 0, 2 |
| why it changed, 18 other companies | 6/18, 1, 5 | 18/18, 0, 6 |
| the question assumes the wrong direction | 2/10, 6, 1 | 10/10, 0, 1 |

- "Before" is `main` measured with the same script. The old checks gave it 29/30 and 30/30: they never looked at the direction.
- **A quarter given as the cause of the year did not improve (9 before, 9 after)**, although the prompt forbids it. The judge of that column was not calibrated.
- The one failure of the first table ("Qual a receita da Suzano...") is not about a change and its prompt is the same as before. Repeated 10 times it was blocked 2 times on `main` and 2 on this branch: the model rewrites "R$ 13.114 milhões" from a passage in billions, and the verifier wants the digits of the passage.
- The true direction comes from the raw CSVs (`golden_derived_dev.jsonl`). An LLM of the same family as the generator reads the direction in the answer. Dev only, and the prompt wording was adjusted while looking at these questions.

## Reading (written by Claude, 2026-12-28): the first three checks

| run | code | all three |
|---|---|---|
| before the fixes | "only what was asked" prompt | 26/30 |
| 1 | date, "O,76", number-first and cut-off 0.65 fixes | 30/30 |
| 2 | same | 28/30 (two answers gave causes no passage states) |
| 3, 4 | plus the tighter causality rule | 30/30, 30/30 |

- These 30 dev questions were used to find and fix the failures, so 30/30 shows the known cases are fixed. It does not estimate quality on new questions, and there is no frozen test for this eval.
- Temperature 0 does not make the model deterministic: a later run can score below 30.
- The causality judge is from the same model family as the generator, so it is not independent.
