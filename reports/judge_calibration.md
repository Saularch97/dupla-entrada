# Faithfulness judge calibration

Judge: `gpt-4.1` with a rubric (generator is `gpt-4.1-mini`: same vendor, different model). Labels: written by Claude by construction (not a human); sheet for Saulo in `judge_sheet_for_saulo.csv`.

| rater vs labels | accuracy | Cohen's kappa |
|---|---|---|
| rubric judge | 97% | 0.93 |
| Ragas Faithfulness (score >= 0.99) | 93% | 0.87 |
| rubric judge vs Ragas | 90% | 0.80 |

Ragas mean score: faithful cases 0.94, unfaithful cases 0.28.

## Disagreements with the labels (judge)

- j09 (faithful): label 1, judge False; unsupported: ["Afirma que 2025 já ocorreu ('foi de 16,2%'), enquanto o contexto apenas informa o valor previsto para 2025, não indicando que o ano já passou ou que o valor já foi realizado."]

## Accuracy by kind of error

- claim_beyond_source: 1/1
- comparison_not_in_source: 1/1
- contradiction: 1/1
- denies_available_fact: 1/1
- extra_fact: 1/1
- faithful: 14/15
- forecast_added: 1/1
- invented_cause: 2/2
- meaning_flipped: 1/1
- number_changed: 2/2
- status_overstated: 1/1
- wrong_source: 1/1
- wrong_year: 1/1
- years_swapped: 1/1

## Reading (written by Claude)

- With 30 cases, one disagreement moves accuracy by 3 points and kappa by about 0.07: treat 0.93 as "good", not as a precise number. Both Ragas and the rubric judge are far better than chance (kappa 0 would be a judge that says "faithful" every time).
- The only miss (j09) is a judge being stricter than my label: the context says "2025" without saying the year is over, and the judge refused to read "foi" as supported. A sensible disagreement; I would not relabel it.
- The cases are single-claim and synthetic, with one planted flaw each. Real answers have several claims and subtler flaws, so real-world agreement will be lower than this.
- Same vendor as the generator, bigger model. A judge from another vendor was not tried.
- Ragas (0.4.4, `ragas.metrics.collections.Faithfulness`, run with the same `gpt-4.1`) scored faithful cases 0.94 and unfaithful 0.28 on average: it separates them, but needs a threshold, and its extra decomposition step costs several calls per case.
- No frozen test split exists for this: the 30 cases are the calibration set only. Faithfulness of the agent's real answers was measured with the cause-check in `reports/e7_mixed.md` and the verifier, not with this judge.
