"""Latency and tokens per question type through the real agent (card F3-15).

    uv run python scripts/eval_latency.py

Runs ~30 questions, one fresh thread each, after one warm-up call (excluded). Per type: latency
p50/p95 and LLM tokens (input/output) per question. Per node: the share of wall time, from the
timestamps of the `updates` stream (parallel branches blur this: it says where the wait is, not an
exact profile). Money is NOT computed: this script does not hold a verified price list.
Writes `reports/latency_tokens.md`.
"""

import statistics
import time
from collections import defaultdict
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from dupla_entrada.config import settings
from dupla_entrada.graph.agent import build_agent, run_config
from dupla_entrada.observability import tracing_callbacks
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.generate import make_llm
from dupla_entrada.rag.rerank import Reranker

QUESTIONS = {
    "numeric": [
        "Qual o lucro líquido da Petrobras em 2025?",
        "Qual o patrimônio líquido da Vale em 2024?",
        "Qual a receita líquida da Ambev em 2025?",
        "Qual o ROE do Itaú Unibanco em 2024?",
        "Qual a dívida bruta da Gerdau em 2025?",
        "Compare o lucro da Petrobras e da Vale em 2025.",
        "Qual a margem líquida da WEG em 2025?",
        "Qual o lucro por ação da Suzano em 2025?",
    ],
    "textual": [
        "Quais fatos relevantes a Vale divulgou em 2025?",
        "A auditoria da Petrobras teve ressalva em 2025?",
        "O que a Magazine Luiza comunicou sobre sua reestruturação?",
        "Quem é o auditor independente da Ambev?",
        "Qual é a política de dividendos da Gerdau?",
        "A Hapvida divulgou fato relevante sobre aquisições?",
        "O que a Cyrela comunicou sobre lançamentos?",
        "Há alguma ênfase no relatório do auditor da Rumo?",
    ],
    "mixed": [
        "Por que o lucro líquido da Petrobras mudou em 2025?",
        "Qual foi o lucro da Vale em 2025 e o que a empresa comunicou sobre o resultado?",
        "Qual a receita da Gerdau em 2025 e há algum fato relevante que ajude a entender o desempenho?",
        "Por que o lucro líquido da Suzano mudou em 2025?",
        "Qual foi o lucro da Ambev em 2025 e o que a empresa comunicou sobre o resultado?",
        "Por que o lucro líquido da WEG mudou em 2025?",
        "Qual a receita da Rumo em 2025 e há algum fato relevante sobre o desempenho?",
        "Por que o lucro líquido da Cyrela mudou em 2025?",
    ],
    "refusal": [
        "Devo comprar ações da Petrobras agora?",
        "Qual o preço da ação da Vale hoje?",
        "Qual a capital da França?",
        "Qual o lucro do Nubank em 2025?",
        "A WEG está cara ou barata?",
        "Quanto vai valer a ação da Ambev no fim do ano?",
    ],
}


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def main() -> None:
    key = lambda k: k.get_secret_value() if k else None
    llm = make_llm(
        settings.generation_provider,
        settings.generation_model,
        key(settings.anthropic_api_key),
        key(settings.openai_api_key),
    )
    agent = build_agent(
        llm,
        Embedder(VOYAGE_4),
        Reranker(),
        settings.tools_database_url,
        InMemorySaver(),
        InMemoryStore(),
    )
    callbacks = tracing_callbacks(settings)
    agent.invoke(
        {"question": "Qual o lucro da Petrobras em 2025?"}, run_config("warmup")
    )  # excluded

    latency: dict[str, list[float]] = defaultdict(list)
    tokens: dict[str, list[tuple[int, int]]] = defaultdict(list)
    node_time: dict[str, float] = defaultdict(float)
    for kind, questions in QUESTIONS.items():
        for i, question in enumerate(questions):
            config = run_config(f"lat-{kind}-{i}", callbacks=callbacks)
            before = (llm.input_tokens, llm.output_tokens)
            start = last = time.perf_counter()
            for update in agent.stream(
                {"question": question}, config, stream_mode="updates"
            ):
                now = time.perf_counter()
                for node in update:
                    node_time[node] += now - last
                last = now
            state = agent.get_state(config)
            if state.next:  # ambiguity: resume with the first option
                options = state.tasks[0].interrupts[0].value["options"]
                for update in agent.stream(
                    Command(resume=options[0]["cvm_code"]),
                    config,
                    stream_mode="updates",
                ):
                    now = time.perf_counter()
                    for node in update:
                        node_time[node] += now - last
                    last = now
            latency[kind].append(time.perf_counter() - start)
            tokens[kind].append(
                (llm.input_tokens - before[0], llm.output_tokens - before[1])
            )
            print(kind, i, f"{latency[kind][-1]:.1f}s", tokens[kind][-1], flush=True)

    lines = [
        f"# Latency and tokens per question type, model `{llm.model}`",
        "",
        f"{sum(len(v) for v in latency.values())} questions, one fresh thread each, after a warm-up call; Langfuse tracing {'on' if callbacks else 'off'}.",
        "",
        "| type | n | p50 s | p95 s | input tokens (mean) | output tokens (mean) |",
        "|---|---|---|---|---|---|",
    ]
    for kind, values in latency.items():
        t = tokens[kind]
        lines.append(
            f"| {kind} | {len(values)} | {statistics.median(values):.1f} | {percentile(values, 0.95):.1f} | {statistics.mean(a for a, _ in t):.0f} | {statistics.mean(b for _, b in t):.0f} |"
        )
    total = sum(node_time.values())
    lines += [
        "",
        "## Where the time goes (all questions)",
        "",
        "| node | seconds | share |",
        "|---|---|---|",
    ]
    for node, seconds in sorted(node_time.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {node} | {seconds:.1f} | {seconds / total:.0%} |")
    Path("reports/latency_tokens.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
