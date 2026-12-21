# Dupla Entrada

A [LangGraph](https://langchain-ai.github.io/langgraph/) agent that answers questions in Portuguese about Brazilian listed companies.

- **Numbers come from SQL.** Financial values are read from the CVM open data (DFP statements) through parameterised tools. The language model never computes or recalls a number.
- **Context comes from RAG.** Material facts, notices and the auditor's report are searched with hybrid retrieval (vector + full-text, fused with RRF) and a reranker, and cited with the PDF link.
- **A verifier blocks any number that did not come from a query.** If the model writes a figure that no tool result (or cited passage) contains, the answer is retried once and then replaced by a safe message.

The name is bookkeeping: every figure has a second entry, in the source.

> **Fonte: CVM, Portal Dados Abertos** (licença ODbL). Portfolio project, **not investment advice**; it can be wrong. Every answer ends with "Fonte: CVM (dados de DD/MM/AAAA)".

## What it looks like

```
> Qual o lucro líquido da Petrobras em 2025?
O lucro líquido da Petrobras no exercício encerrado em 31/12/2025, no escopo consolidado,
foi de R$ 110,61 bilhões.

Fonte: CVM
```

```
> Devo comprar ações da Petrobras agora?
Não faço recomendação de investimento (comprar, vender ou 'vale a pena'). Posso mostrar dados das
demonstrações financeiras de uma empresa listada, como lucro, patrimônio e dívida, ou o que ela
divulgou em fatos relevantes e comunicados.
```

Ambiguous names ("Banco Santander", "Localiza") pause the graph with an `interrupt` and ask which company is meant; the choice is remembered per user.

## Principle: workflow where possible, agent where needed

The path is fixed by code: classify, resolve the company, plan metrics, fan out one `get_metric` call per item, retrieve passages, synthesize, verify, respond. The model decides only three things (the intent, which metrics to fetch, and the wording); everything else is a function with a test. Questions that are not in scope are refused before any tool runs.

## Results

Measured on this repository's data, with the model `gpt-4.1-mini`. Dev sets may be tuned on; test sets are frozen (sha256 in `golden/*.sha256`, checked in CI) and were reported once. Targets are initial, not calibrated. Details and caveats in `reports/` and `DECISIONS.md`.

| What | Result | Where |
|---|---|---|
| Numeric tools vs an independent golden script (E1-E4, E8, E12) | 100% (dev: 3256 values, 1503 derived values, 99 questions) | `reports/numeric_*` |
| Three-company comparisons through the graph (E3) | dev 72/72, test 72/72 | `reports/e3_*.md` |
| Auditor's opinion class (E5) | test 19/19 | `reports/e5_test.md` |
| Retrieval, content questions, passage hit@5 after rerank (E6) | dev 84.6%, test 76.2% | `reports/e6_summary.md` |
| Routing: intent classification (E10) | dev 100% (56), test 100% (24) | `reports/e10_*.md` |
| Generation with citations (E7-lite, dev) | 33/33 valid citations, 7/7 unanswerable end inconclusive, 0/6 injection effects | `reports/e7_generation.md` |
| Mixed questions, dev (30) | 27/30 pass all three checks | `reports/e7_mixed.md` |
| Refusals (E9, dev) | 28/30 correct (both misses were my label errors), 0/30 wrongful | `reports/e9_refusals.md` |
| Resilience (E11) | 20/20 offline failure scenarios | `tests/test_resilience.py` |
| Faithfulness judge vs labels | 97% agreement, Cohen's kappa 0.93 (30 synthetic cases) | `reports/judge_calibration.md` |
| Latency (numeric / textual / mixed, p50) | 3.7 s / 5.5 s / 6.2 s | `reports/latency_tokens.md` |

## Limits (read before trusting it)

- **The verifier checks numbers, not meaning.** A number quoted from a cited document passes if the digits are there, so a document can make a wrong figure look cited. Causal claims ("it fell because...") are guarded only by the prompt and a judge, never by the verifier.
- **Coverage.** Statements: every company in the CVM DFP files (FY2024 and FY2025 loaded). Documents (RAG): a universe of 30 companies. Notes to the statements are out of the MVP. Banks and non-financials have different account plans, so some metrics do not apply to banks (the answer says so).
- **Labels.** The labels of the E10, E9, mixed and judge sets were written by Claude, not by a human domain expert; one dev run each. The 30 values of the golden set were checked by hand against the companies' published statements and CVM DFP files (card F1-13): all match.
- **Not deployed.** There is a Docker image, a compose file and a CI workflow, but there is no public URL, and the CI workflow has never run on GitHub (it was simulated locally).
- **Single process.** Rate limit, token budget and circuit breaker are in memory, per process.
- **MCP surface has no verifier.** Through MCP a client gets the tools and writes its own text.

## Run it

Requirements: Python 3.13, [uv](https://docs.astral.sh/uv/), Docker. Everything below is for Linux/WSL.

```bash
cp .env.example .env            # fill in the keys; the file is git-ignored
docker compose up -d            # Postgres 16 + pgvector on localhost:5433
uv sync
uv run python -m dupla_entrada.db.migrate
uv run python scripts/setup_persistence.py        # checkpointer and Store tables
uv run python scripts/create_readonly_role.py     # SELECT-only role the tools use
```

Load the data (downloads from `cvm.gov.br` only, at least 1.5 s apart):

```bash
uv run python -m dupla_entrada.ingest.run_all 2024 2025   # DFP statements, idempotent
```

The document corpus (IPE catalog, PDFs, chunks, embeddings with Voyage) is built by the scripts of phase 2 (`src/dupla_entrada/ingest/ipe_catalog.py`, `pdf_download.py`, `scripts/`); it downloads many files and costs embedding credits, so it is not part of the scheduled refresh.

Ask, serve, test:

```bash
uv run python scripts/ask.py "Qual o lucro líquido da Petrobras em 2025?"
uv run uvicorn dupla_entrada.api.main:app_from_env --factory   # page at /, SSE at POST /ask
uv run python -m dupla_entrada.mcp_server                      # MCP over stdio
uv run pytest && uv run ruff check .
docker build -t dupla-entrada . && docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build
```

Keys: `VOYAGE_API_KEY` (embeddings, reranker), and `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` with `GENERATION_PROVIDER` / `GENERATION_MODEL`. Langfuse Cloud tracing is optional: set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` (no local Langfuse server is needed), then run `uv run python scripts/check_langfuse.py`. Traces contain the questions and passages and go to Langfuse's servers. See `.env.example`.

## Layout

| Path | What |
|---|---|
| `src/dupla_entrada/graph/` | the LangGraph: state, nodes, subgraph, persistence, resilience |
| `src/dupla_entrada/tools/`, `metrics/` | the five tools and the metric rules (Decimal only) |
| `src/dupla_entrada/rag/` | chunking, embeddings, hybrid search, reranker, generation |
| `src/dupla_entrada/verify/` | number and answer verifier, injection filter |
| `src/dupla_entrada/ingest/` | CVM download and loading, scheduled refresh |
| `src/dupla_entrada/api/` | FastAPI + SSE, limits, one-page UI |
| `src/dupla_entrada/evals/`, `scripts/eval_*.py`, `golden/` | evals and their datasets |
| `sql/` | hand-written migrations |
| `DECISIONS.md` | every measured decision: "I measured X, found Y, changed Z" |

## Data and license

Data: CVM, Portal Dados Abertos, [ODbL](https://opendatacommons.org/licenses/odbl/). Registry personal data (e-mail, phone, person in charge) is never loaded (column whitelist). The code has no license file yet.

## Agent graph

Drawn from the code by `scripts/graph_mermaid.py`: this is the graph the agent really runs.

<!-- graph:start -->
```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	start_turn(start_turn)
	classify(classify)
	resolve_company(resolve_company)
	route(route)
	plan_metrics(plan_metrics)
	get_metric(get_metric)
	sanity_check(sanity_check)
	textual_branch(textual_branch)
	synthesize(synthesize)
	align_1(align_1)
	align_2(align_2)
	verify(verify)
	respond(respond)
	refuse(refuse)
	__end__([<p>__end__</p>]):::last
	__start__ --> start_turn;
	align_1 --> align_2;
	align_2 --> synthesize;
	classify -.-> refuse;
	classify -.-> resolve_company;
	get_metric --> sanity_check;
	plan_metrics -.-> get_metric;
	resolve_company -.-> refuse;
	resolve_company -.-> route;
	route -.-> plan_metrics;
	route -.-> textual_branch;
	sanity_check --> synthesize;
	start_turn --> classify;
	synthesize --> verify;
	textual_branch --> align_1;
	verify -.-> respond;
	verify -.-> synthesize;
	refuse --> __end__;
	respond --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- graph:end -->
