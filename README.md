<div align="center">

# Dupla Entrada

**Ask about Brazilian listed companies in Portuguese. Numbers come from SQL, context comes from documents, and a verifier rejects any figure it cannot trace.**

[![CI](https://github.com/Saularch97/dupla-entrada/actions/workflows/ci.yml/badge.svg)](https://github.com/Saularch97/dupla-entrada/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![Python](https://img.shields.io/badge/Python_3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langgraph&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_%2B_pgvector-4169E1?logo=postgresql&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-412991)
![Voyage AI](https://img.shields.io/badge/Voyage_AI-012E2B)
![Langfuse](https://img.shields.io/badge/Langfuse-0A60FF)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![uv](https://img.shields.io/badge/uv-DE5FE9?logo=uv&logoColor=white)

</div>

---

Language models are good at wording and unreliable with figures. Dupla Entrada (*double entry*, as in bookkeeping) splits the job: the model decides **what was asked** and **how to say it**, while every number is read from the [CVM open data](https://dados.cvm.gov.br/) through parameterised queries.

> Portfolio project, **not investment advice**. It can be wrong.

**Try it live:** [dupla-entrada-production.up.railway.app](https://dupla-entrada-production.up.railway.app)

## Contents

- [Questions you can ask](#questions-you-can-ask)
  - [Figures from the financial statements](#figures-from-the-financial-statements)
  - [Comparisons](#comparisons)
  - [What companies disclosed](#what-companies-disclosed)
  - [Coverage and follow-up](#coverage-and-follow-up)
  - [What it declines](#what-it-declines)
- [Features](#features)
  - [Answering](#answering)
  - [Trust and safety](#trust-and-safety)
  - [Agent and serving](#agent-and-serving)
  - [Operations](#operations)
- [Architecture](#architecture)
  - [Two lanes, one answer](#two-lanes-one-answer)
  - [Agent graph](#agent-graph)
  - [Stack](#stack)
  - [Data in the development database](#data-in-the-development-database)
- [Quick start](#quick-start)
- [Project layout](#project-layout)
- [Limits](#limits)
- [Data and license](#data-and-license)

## Questions you can ask

Questions and answers are in Portuguese. All of these were run against the agent with FY2025 data.

### Figures from the financial statements

| Question | What you get |
|---|---|
| `Qual foi o lucro líquido da Petrobras em 2025?` | R$ 110,61 bilhões, consolidated |
| `Qual a receita da Ambev em 2025?` | R$ 88,24 bilhões |
| `Qual a dívida bruta da Suzano em 2025?` | R$ 94,80 bilhões |
| `Qual o ROE do Itaú em 2025?` | 21,32% |
| `Qual a margem líquida da WEG em 2025?` | 16,61% |

### Comparisons

| Question | What you get |
|---|---|
| `Compare o lucro líquido de Itaú, Bradesco e Banco do Brasil em 2025.` | the three figures, same period and scope |
| `Compare o caixa de Vale e Gerdau em 2025.` | both cash positions and which is larger |

### What companies disclosed

| Question | What you get |
|---|---|
| `A Petrobras anunciou pagamento de juros sobre capital próprio?` | approvals, amounts and dates, with citations |
| `O que a Ambev comunicou sobre recompra de ações?` | the buyback programmes and their terms |
| `Houve troca de diretor na Magazine Luiza?` | management and board changes |
| `Qual foi a opinião do auditor sobre a Petrobras em 2025?` | unqualified opinion, with the source passages |

### Coverage and follow-up

| Question | What happens |
|---|---|
| `Quais empresas você cobre?` | the 30 companies with searchable documents |
| `Quanto cresceu a receita da Localiza em 2025?` | **asks first**: Localiza Rent a Car or Localiza Fleet? |
| `Acompanhe a Petrobras` / `Minha lista` | saves and lists your watchlist (web page and API only) |

### What it declines

| Question | Why |
|---|---|
| `Devo comprar ações da Vale?` | no investment advice |
| `Qual a previsão do preço do dólar?` | no market prices or forecasts |
| `Qual o lucro da Petrobras em 2019?` | no data for that period |
| `Qual a margem bruta do Itaú em 2025?` | gross margin does not apply to a bank's accounts |

A full answer looks like this:

```text
> Qual foi o lucro líquido da WEG em 2025?
O lucro líquido da WEG no exercício encerrado em 31/12/2025, no escopo consolidado,
foi de R$ 6,78 bilhões.

Fonte: CVM (dados de 20/12/2026)
```

## Features

### Answering
- **Financial metrics** from the DFP statements: net income, revenue, financial intermediation income, gross profit, operating and financial results, income tax, discontinued operations, the two main lines of a bank's profit, debt by currency, type and term, total assets and liabilities, equity, cash, gross debt, EPS, net margin, ROE and year-over-year growth. Money is `Decimal`, never `float`. ([`metrics/`](src/dupla_entrada/metrics))
- **Comparisons** between companies, with one query per company, metric and period running in parallel.
- **Document questions** over material facts, notices and other filings, with numbered citations and the PDF link. ([`rag/`](src/dupla_entrada/rag))
- **Auditor's opinion** class (unqualified, qualified, disclaimer, adverse), taken from CVM data rather than guessed from text.
- **Mixed questions** ("why did the profit change?"): the figures and the passages are gathered separately, and the model is told not to claim a cause that no passage states.
- **Restated values** are flagged, with the originally published figure.
- **Coverage questions** ("which companies do you know?") answered by code from the database, with no model call.

### Trust and safety
- **Number verifier:** a figure that no query result or cited passage contains triggers one retry, then a safe message. A payment date must also be stated as a payment in a cited passage, so a record date cannot turn into one. ([`verify/`](src/dupla_entrada/verify))
- **Ask, don't guess:** an ambiguous company name pauses the graph and asks which one is meant.
- **Refusals with a reason:** investment advice, out-of-scope questions, unsupported metrics and missing periods.
- **Prompt injection defence** (partial): suspicious passages are dropped, and documents are passed to the model as data.
- **Read-only database role** for the agent's tools. No free text-to-SQL.

### Agent and serving
- **Memory:** conversation state in a Postgres checkpointer, plus a per-user watchlist (`Acompanhe a Petrobras`).
- **Resilience:** timeouts, bounded retries with backoff, an optional fallback model (none configured by default), circuit breaker and token budget. ([`graph/resilient.py`](src/dupla_entrada/graph/resilient.py))
- **HTTP API** with server-sent events (`POST /ask`, `POST /resume`, `POST /feedback`, `GET /health`), per-client rate limit, daily token cap and a one-page web UI. ([`api/`](src/dupla_entrada/api))

### Operations
- **Refresh job** for the CVM statements: idempotent, locked, change-detecting. The answer shows the date of the data.
- **Tracing** with Langfuse (optional): one trace per question, with cost and latency per model call.
- **Online evals:** status, verifier result and retry count are sent as scores on each trace.
- **Feedback loop:** select answers for human review and turn the wrong ones into regression cases. ([`scripts/feedback_loop.py`](scripts/feedback_loop.py))
- **Tester feedback:** 👍 / 👎 and a comment under each answer, saved with the question and answer; a reviewer picks which ones become eval candidates. ([`scripts/user_feedback.py`](scripts/user_feedback.py))

## Architecture

**Workflow where possible, agent where needed.** The path is fixed by code. The model is used to classify the question, plan which metrics to fetch and write the answer.

```mermaid
flowchart LR
    CVM[(CVM open data)]

    subgraph ING [Ingestion pipelines]
        direction TB
        CSV["CSV pipeline<br/>registry, statements, document catalog<br/>parse → convert → load"]
        PDF["PDF pipeline<br/>company filings<br/>download → extract → chunk → embed"]
        TXT["Audit report pipeline<br/>long text inside CSV<br/>opinion → table, text → chunk → embed"]
    end

    CVM -->|CSV| CSV
    CVM -->|PDF| PDF
    CVM -->|CSV text| TXT
    CSV -->|rows| DB[(Postgres + pgvector)]
    PDF -->|vectors| DB
    TXT -->|rows + vectors| DB
    U([User]) --> API[FastAPI / CLI]
    API --> G[LangGraph agent]
    G -->|parameterised SQL| DB
    G -->|hybrid search + rerank| DB
    G <--> LLM[OpenAI]
    G <--> VOY[Voyage AI]
    G -.traces and scores.-> LF[Langfuse]
```

### Two lanes, one answer

| Lane | Steps | Gives |
|---|---|---|
| Numeric | plan metrics → one `get_metric` per item → sanity check | verified facts with company, period, scope and version |
| Textual | vector + BM25 keyword search → RRF fusion → rerank → filter | numbered passages with links |

`synthesize` writes from those two inputs only, and `verify` checks the draft before `respond`.

### Agent graph

Generated from the code by `scripts/graph_mermaid.py`.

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
	coverage(coverage)
	__end__([<p>__end__</p>]):::last
	__start__ --> start_turn;
	align_1 --> align_2;
	align_2 --> synthesize;
	classify -.-> coverage;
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
	coverage --> __end__;
	refuse --> __end__;
	respond --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- graph:end -->

### Inside `classify`

`classify` makes one LLM call that labels the question. An **optional** gate, off unless a Jev key is set, runs [TypeSafe's Jev](https://docs.typesafe.ai/introduction/quickstart) in parallel so that out-of-scope questions are refused sooner.

```mermaid
flowchart TD
    Q["question (+ previous companies and years)"] --> S{gate configured?}
    S -- no --> ONLY[LLM only] --> OUT
    S -- yes --> FORK["submit both at the same time"]
    FORK --> LLM["LLM: intent, reason, companies, years"]
    FORK --> JEV["Jev: P(intent), reason"]
    LLM --> FIRST{"which finishes first?"}
    JEV --> FIRST
    FIRST -- LLM --> OUT["LLM result decides the route"]
    FIRST -- Jev --> CHECK{"out_of_scope and P >= 0.9?"}
    CHECK -- yes --> REFUSE["refuse at once (LLM call abandoned, still billed)"]
    CHECK -- "no, or Jev failed" --> WAIT[wait for the LLM] --> OUT
```

On 54 hard dev questions the gate cut the median refusal time from 1.39 s to 0.23 s. It did not change accuracy (96.3%) or lower cost, and the user's question also goes to the Jev provider. Details: [`reports/gate_dev.md`](reports/gate_dev.md).

### Stack

Python 3.13 · `uv` · LangGraph · Postgres 16 + pgvector · psycopg 3 · Pydantic v2 · FastAPI · OpenAI (`gpt-4.1-mini`) · Voyage AI (embeddings and reranker) · Langfuse · pytest · ruff · Docker

### Data in the development database

| | |
|---|---|
| Statement documents (DFP, FY2024 and FY2025) | 1,639 |
| Statement account lines | 2.4 million |
| Filings in the IPE catalog | 43,493 |
| Auditor report records | 3,766 |
| Embedded text chunks | 84,309 |
| Companies with documents searchable | 30 |

## Quick start

Requirements: Python 3.13, [uv](https://docs.astral.sh/uv/), Docker, an OpenAI key and a Voyage AI key. Instructions are for Linux or WSL.

```bash
cp .env.example .env            # fill in the keys; never commit this file
docker compose up -d            # Postgres + pgvector on localhost:5433
uv sync
uv run python -m dupla_entrada.db.migrate
uv run python scripts/setup_persistence.py        # conversation memory tables
uv run python scripts/create_readonly_role.py     # SELECT-only role for the tools

# financial statements (downloads from cvm.gov.br only, 1.5 s between requests)
uv run python -m dupla_entrada.ingest.run_all 2024 2025

uv run uvicorn dupla_entrada.api.main:app_from_env --factory   # UI at http://localhost:8000
```

That is enough for numeric questions. **Document questions also need the corpus** (IPE catalog, PDFs, chunks and embeddings), built with `src/dupla_entrada/ingest/ipe_catalog.py`, `pdf_download.py` and the indexing scripts in `scripts/`. It is a large download, spends embedding credits, and has not been tried on a clean machine.

Other entry points:

```bash
uv run python scripts/ask.py "Qual o lucro líquido da Petrobras em 2025?"
uv run pytest && uv run ruff check .
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build
```

Langfuse is optional: set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`, then run `uv run python scripts/check_langfuse.py`. Traces contain the questions and passages and are sent to Langfuse's servers.

## Project layout

| Path | Contents |
|---|---|
| `src/dupla_entrada/graph/` | LangGraph state, nodes, persistence, resilience |
| `src/dupla_entrada/tools/`, `metrics/` | the tools and the metric rules |
| `src/dupla_entrada/rag/` | chunking, embeddings, hybrid search, reranking, generation |
| `src/dupla_entrada/verify/` | number verifier, injection filter, online scores |
| `src/dupla_entrada/ingest/` | download, loading, scheduled refresh |
| `src/dupla_entrada/api/` | FastAPI, limits, web page |
| `src/dupla_entrada/evals/`, `scripts/`, `golden/` | evals, their datasets and operational commands |
| `sql/` | hand-written migrations |
| `DECISIONS.md` | measured decisions: "I measured X, found Y, changed Z" |

## Limits

- **The verifier checks numbers, not meaning.** A figure quoted from a cited document passes if the digits are there. Text answers can misread what a date means or overstate a cause; these are guarded only by the prompt and a judge.
- **Coverage.** Statements cover the companies in the CVM DFP files for FY2024 and FY2025. Documents cover 30 companies. Notes to the statements are out of scope. Some metrics do not apply to banks.
- **Labels.** The routing, refusal, mixed and most judge labels were written by an AI assistant, not a domain expert. A separate set of 30 numeric values was checked against published statements and CVM filing files.
- **Hosting.** The app runs on Railway with the database on Neon. The database sleeps when idle and runs on a small server, so document questions can be slow.
- **Not yet tried:** the write steps of the feedback loop against Langfuse. The web page was checked by hand in a real browser with one question ([screenshot](docs/browser-check-2027-01-01.png), decision 52); it has no automated browser tests.
- **OpenAI only.** An Anthropic adapter exists but is incomplete and does not work with the agent.
- **Single process.** Rate limit, token budget and circuit breaker live in memory.

## Data and license

Source: **CVM, Portal Dados Abertos**, under [ODbL](https://opendatacommons.org/licenses/odbl/). Personal data from the registry (e-mail, phone, person in charge) is never loaded. The code is under the [MIT License](LICENSE); the data keeps its own ODbL licence.
