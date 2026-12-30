"""The real agent: every stub replaced by its implementation (cards F3-02 .. F3-06).

`build_agent` wires the dependencies (LLM, embedder, reranker, database url) into the nodes and
compiles the graph. Anything with I/O is passed in, so tests build the same graph with fakes.
"""

from collections.abc import Callable

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore

from dupla_entrada.graph.answer import (
    refuse_node,
    respond_node,
    synthesize_node,
    verify_node,
)
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.classify import DEFAULT_PROMPT, classify_node
from dupla_entrada.graph.coverage import coverage_node, db_coverage_reader
from dupla_entrada.graph.gate import Gate
from dupla_entrada.graph.numeric import (
    db_tools,
    get_metric_node,
    plan_node,
    sanity_node,
)
from dupla_entrada.graph.resolve import db_resolver, resolve_node
from dupla_entrada.graph.textual import db_textual_subgraph

RECURSION_LIMIT = 30  # the second brake: the verify counter is the first


def build_agent(
    llm,
    embedder,
    reranker,
    database_url: str,
    checkpointer: BaseCheckpointSaver | None = None,
    store: BaseStore | None = None,
    prompt: str = DEFAULT_PROMPT,
    source_line: "str | Callable[[], str]" = "Fonte: CVM",
    gate: Gate | None = None,
    gate_threshold: float = 0.9,
) -> CompiledStateGraph:
    run_tool, plan_types, latest_year = db_tools(database_url)
    nodes = {
        "classify": classify_node(llm, prompt, gate, gate_threshold),
        "resolve_company": resolve_node(db_resolver(database_url)),
        "plan_metrics": plan_node(llm, plan_types, latest_year),
        "get_metric": get_metric_node(run_tool),
        "sanity_check": sanity_node,
        "textual_branch": db_textual_subgraph(database_url, embedder, reranker),
        "synthesize": synthesize_node(llm),
        "verify": verify_node,
        "respond": respond_node(source_line),
        "refuse": refuse_node(source_line),
        "coverage": coverage_node(db_coverage_reader(database_url), source_line),
    }
    return build_graph(nodes=nodes, checkpointer=checkpointer, store=store)


def run_config(
    thread_id: str, user_id: str = "anonymous", callbacks: list | None = None
) -> dict:
    config: dict = {
        "configurable": {"thread_id": thread_id, "user_id": user_id},
        "recursion_limit": RECURSION_LIMIT,
    }
    if (
        callbacks
    ):  # e.g. the Langfuse handler: one trace per call, with the thread as the session
        config["callbacks"] = callbacks
        config["run_name"] = "dupla-entrada"  # the name of the trace in Langfuse
        config["metadata"] = {
            "langfuse_session_id": thread_id,
            "langfuse_user_id": user_id,
            "langfuse_tags": ["dupla-entrada"],
        }
    return config
