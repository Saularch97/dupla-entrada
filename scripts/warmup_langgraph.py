"""LangGraph warm-up without an LLM (card F0-03).

Three small graphs, each built by its own function so tests can import them:

1. build_branch_graph: classify -> (router) -> number | text -> join
2. build_conflict_graph: fan-out, two nodes write the same key, no reducer (fails)
3. build_reducer_graph: same fan-out, the shared key has a reducer (works)
"""

import operator
from typing import Annotated, TypedDict

from langgraph.errors import InvalidUpdateError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

# ---------------------------------------------------------------------------
# 1. Branch graph: only ONE of the two branches runs
# ---------------------------------------------------------------------------


class BranchState(TypedDict):
    text: str
    kind: str
    result: str
    answer: str


def classify(state: BranchState) -> dict:
    """Node: writes `kind`. Digit in the text -> "number", else "text"."""
    if any(char.isdigit() for char in state["text"]):
        return {"kind": "number"}
    return {"kind": "text"}


def route_by_kind(state: BranchState) -> str:
    """Router: only reads state and returns the name of the next node."""
    if state["kind"] == "number":
        return "number"
    return "text"


def number(state: BranchState) -> dict:
    return {"result": "way number"}


def text(state: BranchState) -> dict:
    return {"result": "way text"}


def join(state: BranchState) -> dict:
    return {"answer": state["result"]}


def build_branch_graph() -> CompiledStateGraph:
    builder = StateGraph(BranchState)
    builder.add_node("classify", classify)
    builder.add_node("number", number)
    builder.add_node("text", text)
    builder.add_node("join", join)

    builder.add_edge(START, "classify")
    builder.add_conditional_edges(
        "classify", route_by_kind, {"number": "number", "text": "text"}
    )
    builder.add_edge("number", "join")
    builder.add_edge("text", "join")
    builder.add_edge("join", END)
    return builder.compile()


# ---------------------------------------------------------------------------
# 2 and 3. Fan-out: BOTH branches run in the same superstep
# ---------------------------------------------------------------------------


class ConflictState(TypedDict):
    text: str
    # Plain key: LangGraph keeps a single value per superstep (LastValue channel).
    node_result: list[str]
    final_result: str


class ReducerState(TypedDict):
    text: str
    # Annotated key: concurrent writes are combined with operator.add (list concat).
    node_result: Annotated[list[str], operator.add]
    final_result: str


def text_node(state: ConflictState | ReducerState) -> dict:
    return {"node_result": ["is a text"]}


def number_node(state: ConflictState | ReducerState) -> dict:
    return {"node_result": ["is a number"]}


def fan_join(state: ConflictState | ReducerState) -> dict:
    return {"final_result": ", ".join(state["node_result"])}


def _build_fan_out_graph(state_schema: type) -> CompiledStateGraph:
    builder = StateGraph(state_schema)
    builder.add_node("text_node", text_node)
    builder.add_node("number_node", number_node)
    builder.add_node("join", fan_join)

    # Two plain edges out of START: both nodes run in the same superstep.
    builder.add_edge(START, "text_node")
    builder.add_edge(START, "number_node")
    # `join` waits for both branches.
    builder.add_edge("text_node", "join")
    builder.add_edge("number_node", "join")
    builder.add_edge("join", END)
    return builder.compile()


def build_conflict_graph() -> CompiledStateGraph:
    """Experiment 1: no reducer. Running it raises InvalidUpdateError."""
    return _build_fan_out_graph(ConflictState)


def build_reducer_graph() -> CompiledStateGraph:
    """Experiment 2: same graph, with a reducer on `node_result`."""
    return _build_fan_out_graph(ReducerState)


if __name__ == "__main__":
    branch_graph = build_branch_graph()
    print(branch_graph.invoke({"text": "heloo wordl"}))
    print(branch_graph.invoke({"text": "lucro de 2024"}))

    try:
        build_conflict_graph().invoke({"text": "heloo wordl"})
    except InvalidUpdateError as error:
        print(f"Experiment 1 failed as expected: {type(error).__name__}: {error}")

    reducer_graph = build_reducer_graph()
    print(reducer_graph.invoke({"text": "heloo wordl"}))

    # Experiment 3: the diagram.
    print(reducer_graph.get_graph().draw_mermaid())
