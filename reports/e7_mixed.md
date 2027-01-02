# Mixed questions (dev, 30), model `gpt-4.1-mini`

| check | passed |
|---|---|
| paused to ask which company (resumed with the first option) | 1/30 |
| status answered | 30/30 |
| cites a verified number | 30/30 |
| cites a document | 30/30 |
| no unsupported cause (judge) | 29/30 |
| **all three** | **29/30** |

## Direction of the change (net income 2025 vs 2024)

| questions | right | said the opposite | a quarter given as the cause of the year |
|---|---|---|---|
| why it changed, the companies above | 10/10 | 0 | 0 |
| why it changed, other companies | 18/18 | 0 | 1 |
| the question assumes the wrong direction | 10/10 | 0 | 0 |

## Cases that failed a check

### Por que o lucro líquido da Petrobras mudou em 2025?
status answered, intent mixed, number True, doc True, cause False; judge: A resposta afirma que o aumento do lucro líquido foi causado pelo ganho com variação cambial devido à valorização do real frente ao dólar, o que está explicitamente mencionado na passagem [2]. No entanto, a resposta não menciona outras causas citadas na passagem, como maiores vendas de derivados no mercado interno e redução das despesas operacionais, que também contribuíram para o EBITDA e, consequentemente, para o lucro líquido. Portanto, nem toda causa afirmada na resposta está suportada pelos documentos fornecidos.

O lucro líquido da PETRÓLEO BRASILEIRO S.A. - PETROBRAS aumentou de R$ 37,01 bilhões (2024) para R$ 110,61 bilhões (2025), no consolidado. Motivo, segundo os documentos: ganho com variação cambial, refletindo a valorização do real frente ao dólar [2].

Na demonstração de resultados, o que mais contribuiu para essa variação foi o resultado financeiro, de -R$ 82,47 bilhões (2024) para R$ 4,97 bilhões (2025). Isso mostra onde o resultado mudou, não o motivo.

Fonte: CVM

### Por que o lucro líquido da CPFL Energia mudou em 2025?
direction: expected down, stated down, quarter as cause True

O lucro líquido da CPFL ENERGIA SA caiu de R$ 5,76 bilhões (2024) para R$ 5,74 bilhões (2025), no consolidado. Motivo, segundo os documentos: maiores despesas financeiras líquidas, compensadas pelo melhor desempenho do EBITDA e menor alíquota efetiva no trimestre [1].

Na demonstração de resultados, o que mais contribuiu para essa variação foi o resultado financeiro, de -R$ 2,74 bilhões (2024) para -R$ 2,96 bilhões (2025). Na direção contrária, pesou o resultado operacional (antes do resultado financeiro e dos impostos), de R$ 10,83 bilhões (2024) para R$ 11,05 bilhões (2025). Isso mostra onde o resultado mudou, não o motivo.

Fonte: CVM


## Reading (written by Claude, 2027-01-01): debt and banks (decision 71)

- One run of `gpt-4.1-mini` on `63b7c52`: 28/30 (30/30 in the run before), direction 38/38.
- Suzano, "qual a receita...": blocked by the verifier. It is not a question about a change, so the code of this decision does not run for it. Asked 10 times, it is blocked 4 times on `main` and 2 times here, always for "R$ 13.113,718 milhões".
- Magazine Luiza: the judge objected to the sentence written by code ("financial figures without linking them to specific reasons"). The sentence says itself that it shows where, not why. The judge only reads passages, so it cannot confirm a figure from the statements.

## Reading (written by Claude, 2027-01-01): where the profit changed (decision 70)

- The tables above are one run of `gpt-4.1-mini` on the code of decision 70 (PR #18). Code now adds a sentence from the income statement; it is in 33 of 38 direction answers (the other 5 are banks).
- "A quarter given as the cause" went from 1 to 0 (Localiza). This is **not** an effect of the new sentence: the flag was read as a false alarm of the judge before, and the model's text varies between runs.
- Localiza set the second sentence ("na direção contrária"): its operating result rose R$ 2.0 billion and its profit R$ 0.06 billion, so one line alone misled.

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
