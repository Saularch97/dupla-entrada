# E6: chunking variants on a mini-corpus (F2-10)

Mini-corpus: 20 labelled documents + 300 random ones. 39 DEV content questions, passage-level. `structure` = by article / by paragraph with a token ceiling; `window` = fixed window of `size` tokens and `overlap`. 1 question = 2.6 points.

| variant | chunks | mean tokens | system | company filter | hit@1 | hit@5 | hit@20 | MRR |
|---|---|---|---|---|---|---|---|---|
| structure_480 | 6514 | 376 | vector | no | 69.2% | 84.6% | 89.7% | 0.769 |
| structure_480 | 6514 | 376 | vector | yes | 71.8% | 89.7% | 100.0% | 0.799 |
| structure_480 | 6514 | 376 | hybrid | no | 59.0% | 71.8% | 92.3% | 0.669 |
| structure_480 | 6514 | 376 | hybrid | yes | 59.0% | 84.6% | 97.4% | 0.703 |
| structure_480 | 6514 | 376 | rerank | no | 82.1% | 92.3% | 92.3% | 0.865 |
| structure_480 | 6514 | 376 | rerank | yes | 84.6% | 97.4% | 97.4% | 0.906 |
| structure_240 | 12933 | 194 | vector | no | 71.8% | 84.6% | 94.9% | 0.786 |
| structure_240 | 12933 | 194 | vector | yes | 71.8% | 92.3% | 100.0% | 0.804 |
| structure_240 | 12933 | 194 | hybrid | no | 41.0% | 64.1% | 92.3% | 0.524 |
| structure_240 | 12933 | 194 | hybrid | yes | 56.4% | 79.5% | 89.7% | 0.661 |
| structure_240 | 12933 | 194 | rerank | no | 69.2% | 92.3% | 92.3% | 0.801 |
| structure_240 | 12933 | 194 | rerank | yes | 71.8% | 89.7% | 89.7% | 0.808 |
| window_500_75 | 5805 | 489 | vector | no | 74.4% | 92.3% | 97.4% | 0.829 |
| window_500_75 | 5805 | 489 | vector | yes | 79.5% | 97.4% | 100.0% | 0.863 |
| window_500_75 | 5805 | 489 | hybrid | no | 53.8% | 74.4% | 92.3% | 0.657 |
| window_500_75 | 5805 | 489 | hybrid | yes | 66.7% | 87.2% | 97.4% | 0.739 |
| window_500_75 | 5805 | 489 | rerank | no | 84.6% | 92.3% | 92.3% | 0.880 |
| window_500_75 | 5805 | 489 | rerank | yes | 87.2% | 97.4% | 97.4% | 0.917 |
| window_250_40 | 11648 | 247 | vector | no | 51.3% | 84.6% | 89.7% | 0.668 |
| window_250_40 | 11648 | 247 | vector | yes | 53.8% | 87.2% | 100.0% | 0.699 |
| window_250_40 | 11648 | 247 | hybrid | no | 46.2% | 64.1% | 89.7% | 0.568 |
| window_250_40 | 11648 | 247 | hybrid | yes | 48.7% | 79.5% | 89.7% | 0.607 |
| window_250_40 | 11648 | 247 | rerank | no | 74.4% | 89.7% | 89.7% | 0.812 |
| window_250_40 | 11648 | 247 | rerank | yes | 74.4% | 89.7% | 89.7% | 0.812 |
| window_500_0 | 5013 | 484 | vector | no | 76.9% | 92.3% | 97.4% | 0.837 |
| window_500_0 | 5013 | 484 | vector | yes | 79.5% | 97.4% | 100.0% | 0.862 |
| window_500_0 | 5013 | 484 | hybrid | no | 53.8% | 76.9% | 94.9% | 0.642 |
| window_500_0 | 5013 | 484 | hybrid | yes | 64.1% | 84.6% | 100.0% | 0.722 |
| window_500_0 | 5013 | 484 | rerank | no | 84.6% | 94.9% | 94.9% | 0.897 |
| window_500_0 | 5013 | 484 | rerank | yes | 84.6% | 100.0% | 100.0% | 0.919 |
