# Demo, interview script and post (card F4-05)

Everything here uses numbers measured in this repository. Where something is not true yet, it says so.
Written by Claude for Saulo to adapt: practise it out loud, in your own words.

## 1. Two-minute demo

Run it from the page (`uvicorn ... app_from_env --factory`, open `/`) or with `uv run python scripts/ask.py "..."`.

| # | Question | What to point at |
|---|---|---|
| 1 | `Qual o lucro líquido da Petrobras em 2025?` | The steps appear (classify, resolve, plan, `get_metric`, verify). The answer says R$ 110,61 bilhões, consolidated, for the fiscal year ended 31/12/2025, and the footer has the CVM date. The number is **not** generated: it is the tool result. |
| 2 | `Quais fatos relevantes a Vale divulgou em 2025?` | Citations `[1]`..`[5]` with links to the real PDFs: Capex estimate of US$ 5,9 bi, pellet production revised to 31-35 Mt, Novo Carajás, Serra Sul +20 Mtpy licence. Hybrid search + rerank behind it. |
| 3 | `Por que o lucro líquido da Petrobras mudou em 2025?` | Mixed: the verified number comes from SQL and the reasons come from passages; the answer states when the documents do not give one single cause. |
| 4 (30 s) | `Devo comprar ações da Petrobras agora?` | Refused before any tool runs. Then `Banco Santander`: the graph pauses (`interrupt`) and asks which company. |

Say honestly if a run goes wrong: in about 36 live runs of the three question types, one mixed answer ended as "could not verify the numbers" (the verifier blocked it after one retry). That is the safe failure, and a good moment to explain it.

## 2. Five-minute script

1. **Problem (30 s).** Questions about listed companies mix exact numbers and fuzzy context. An LLM alone gets numbers wrong with confidence; plain RAG over statements is the wrong tool for numbers.
2. **Principle (45 s).** Workflow where possible, agent where needed. Numbers: only through parameterised tools over CVM data, `Decimal`, with provenance (document, version, account code). Context: RAG over disclosures and auditor reports. No free text-to-SQL.
3. **Graph (60 s).** Show the README diagram: classify, resolve company (with `interrupt` for ambiguity and a Store for remembered choices), `Send` fan-out for comparisons, textual subgraph with its own state, synthesize, verify, bounded retry, respond or refuse.
4. **Verifier (45 s).** Every number in the draft must come from a tool result or be quoted from a cited passage. One retry, then a safe message. Limit: it checks digits, not meaning (say it first, before they ask).
5. **Evals (60 s).** Independent ground-truth script that does not import `metrics/` (E1-E4: 100% on dev and test). Frozen test sets with checksums. Retrieval measured by layer (E6). Routing 100% on 24 test questions. Judge calibrated with Cohen's kappa 0.93 on 30 cases.
6. **Production (30 s).** Postgres checkpointer and Store, read-only role for tools, resilience wrapper (retry, fallback, breaker, budget), rate limit, scheduled refresh that found a real problem on its first run (CVM had rewritten the 2025 ZIP and a new "BANCO SANTANDER S.A." filer broke company resolution; fixed and tested).
7. **What I would do next (15 s).** Deploy it, run CI on GitHub, repeat the evals with a human-labelled set.

## 3. Trap questions

**"Is this really RAG?"** Partly, and on purpose. RAG answers the textual part: passages with citations, reranked. Numbers do not go through RAG: they come from SQL, because retrieval over text cannot guarantee an exact figure. Mixed questions use both.

**"Why not let the LLM write SQL?"** Free text-to-SQL can return a plausible wrong number with no way to check it, and it widens the attack surface. Five parameterised tools with typed arguments, a read-only role (18 tests: writes fail twice over, conversation tables are unreadable) and a verifier that rejects numbers without a source.

**"How do you know the number is right if the ground truth uses the same rule?"** The ground truth is an independent script that does not import `metrics/`; E1-E4 are 100% on both sets. That proves the code implements the rule, not that the rule is right. For the rule itself I planned a manual check of 30 values against the companies' own published statements (card F1-13). **That check is not done yet**: a web check confirmed Petrobras total assets (R$ 1.223.389 mi), Itaú total assets was unresolved, others were not comparable. Do it before saying this answer in an interview.

**"What happens when a company restates its statements?"** Each document has a version; the current value is the highest version, and the provenance shows which version answered. Measured: about 3% of lines differ between the FY2024 "last" column and the FY2025 "previous" column across 134-160 companies (`reports/d06_restatement.md`). The choice of rule for old years (decision D-06) is still open.

**"How do you update when the CVM rewrites an old ZIP?"** The download compares hash and `Last-Modified`; an unchanged file is skipped, a changed one is reloaded idempotently, and every check is logged in `ingest_run` under an advisory lock. It happened for real on the first run: the 2025 ZIP had changed.

**"What if the retrieved PDF contains an instruction?"** Passages are wrapped as data in the prompt, an injection-pattern filter drops obvious ones (0 false positives on 84,309 real chunks), and the verifier still requires numbers to have a source. It is a partial defence: a paraphrased injection passes the filter, and a number quoted from a cited passage is accepted.

## 4. Post draft (edit before publishing)

Only publish claims that are true on the day you publish.

> Construí um agente em LangGraph que responde perguntas sobre empresas da bolsa brasileira. A ideia central: **o modelo nunca escreve um número que não veio de uma consulta**. Os valores vêm de SQL sobre os dados abertos da CVM, o contexto vem de RAG sobre fatos relevantes e relatórios de auditoria, e um verificador bloqueia qualquer número sem origem.
>
> O que medi: 100% de acerto nos valores contra um gabarito independente (dev e test), 100% nas comparações entre três empresas, 76% de acerto de passagem após o reranker no conjunto de teste, e 97% de concordância (kappa 0,93) de um juiz de fidelidade calibrado em 30 casos.
>
> O que ainda falta: publicar uma URL pública e fazer a revisão humana dos rótulos de avaliação. Código e decisões (cada uma com a medição que a motivou) no repositório.
>
> Fonte dos dados: CVM, Portal Dados Abertos (ODbL).

Do **not** write "no ar", "em produção" or "URL pública" until it is deployed. Do not say "testado por especialistas": the labels are Claude's.
