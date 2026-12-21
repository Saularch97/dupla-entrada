"""Ask the real agent one question from the terminal (live: OpenAI/Anthropic + Voyage).

uv run python scripts/ask.py "Qual o lucro líquido da Petrobras em 2025?"
"""

import sys

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from dupla_entrada.config import settings
from dupla_entrada.freshness import freshness_line
from dupla_entrada.graph.agent import build_agent, run_config
from dupla_entrada.observability import flush_tracing, tracing_callbacks
from dupla_entrada.rag.embed import VOYAGE_4, Embedder
from dupla_entrada.rag.generate import make_llm
from dupla_entrada.rag.rerank import Reranker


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
        source_line=freshness_line(settings.tools_database_url),
    )
    config = run_config("cli", callbacks=tracing_callbacks(settings))
    try:
        for event in agent.stream(
            {"question": " ".join(sys.argv[1:])}, config, stream_mode="updates"
        ):
            print("·", ", ".join(event))
    finally:
        flush_tracing()  # a short-lived process must send its traces before it exits
    state = agent.get_state(config)
    if state.next:  # paused at an interrupt
        print("PAUSED:", state.tasks[0].interrupts[0].value)
        return
    print("\n" + state.values["answer"])


if __name__ == "__main__":
    main()
