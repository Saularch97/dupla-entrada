# Review rules

Rules for reviewing a pull request in this repository. Report broken rules and real bugs, most
serious first, each with the reason. Then list what is untested.

## Numbers
- Every monetary value is `Decimal`, never `float`.
- A number in an answer exists only if it came from a tool with provenance and passed the verifier.
  No LLM computes or recalls values.
- An account or period that is not found is an explicit error, never a silent `None` or zero.
- No free text-to-SQL: only parameterized tools, on a read-only database user.

## Data
- Source: CVM open data (ODbL). Every answer and the README carry "Fonte: CVM".
- Only `cvm.gov.br` hosts for bulk downloads, at least 1.5 s between requests.
- No personal data from the company registry: columns are whitelisted.
- CSVs are Latin-1 with `;`. `ESCALA_MOEDA` is converted to reais at load time, keeping the original.
- Statement rows are joined on `(CD_CVM, DT_REFER, VERSAO)`; the current value is the highest version.
- A fiscal year is not a calendar year: use `DT_FIM_EXERC`.

## Evals
- The ground truth for numeric evals comes from a script that does not import `metrics/`.
- Test sets are frozen: no prompt, threshold, weight or rule is tuned on test. Tune on dev.
- A change to a prompt, threshold or retrieval rule reports its dev eval result.
- An eval check is not loosened just to raise a score: a change to a check says why it was wrong.

## Code
- English for code, comments, docstrings, commits, docs and database names. Portuguese (pt-BR) for
  LLM prompts, searched text, golden questions and answers shown to the user.
- Typed, small functions; pure logic separated from I/O.
- Idempotent: running twice does not change the state.
- Nothing claims a feature that does not exist.
- No secrets, `.env` or data dumps in the repository.
