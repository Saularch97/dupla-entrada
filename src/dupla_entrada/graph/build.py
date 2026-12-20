"""The agent graph with every node as a STUB (card F3-01, spec section 6).

Each node writes fixed values, so the topology can be tested before any node is real. Later cards
replace one stub at a time (F3-02 classify, F3-03 resolve_company, F3-04 numeric branch, ...).

    classify -> resolve_company -> (ambiguous: ask_user -> resolve_company)
             -> route -> numeric branch  plan_metrics -> [Send get_metric] -> sanity_check ---+
                      -> textual branch  retrieve -> rerank -> grade_evidence ----------------+
                                                                                              v
                                          synthesize -> verify -(fail, once)-> synthesize
                                                          `-> respond

Both branches are three supersteps long on purpose: a "mixed" question runs them in parallel and
they reach `synthesize` in the SAME step, so it runs once. A test guards that (F3-10 revisits it).
"""

from collections.abc import Callable

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.state import (
    MAX_VERIFY_RETRIES,
    Intent,
    MetricRequest,
    State,
    Verdict,
)

VerifyFn = Callable[[State], Verdict]

INTENTS: tuple[Intent, ...] = ("numeric", "textual", "mixed")


# --- routers (read state, return the next node names; no writes) -------------------


def after_resolve(state: State) -> str:
    return "ask_user" if state.get("ambiguous") else "route"


def route(state: State) -> list[str]:
    """Where the question goes. `mixed` starts both branches in the same step."""
    intent = state["intent"]
    if intent == "numeric":
        return ["plan_metrics"]
    if intent == "textual":
        return ["retrieve"]
    return ["plan_metrics", "retrieve"]


def fan_out(state: State) -> list[Send]:
    """One `get_metric` task per planned (company, metric, period)."""
    return [Send("get_metric", request) for request in state["plan"]]


def after_verify(state: State) -> str:
    """Retry synthesize once on a failed verdict, then give up and respond."""
    if state["verdict"]["ok"]:
        return "respond"
    return "synthesize" if state["synth_attempts"] <= MAX_VERIFY_RETRIES else "respond"


# --- stub nodes (write fixed values) ---------------------------------------------


def stub_resolve_company(state: State) -> dict:
    return {"entities": [{"cvm_code": 9512, "name": "STUB"}], "ambiguous": False}


def stub_ask_user(state: State) -> dict:
    return {"ambiguous": False}  # F3-03 replaces this with a real interrupt


def stub_plan_metrics(state: State) -> dict:
    plan: list[MetricRequest] = [
        {"cvm_code": 9512, "metric": "net_income", "fiscal_year": 2025},
        {"cvm_code": 9512, "metric": "equity", "fiscal_year": 2025},
    ]
    return {"plan": plan}


def stub_get_metric(request: MetricRequest) -> dict:
    """Receives the `Send` payload (not the graph state)."""
    result = {**request, "value": "STUB", "provenance": "stub"}
    return {"numeric_results": [result]}


def stub_sanity_check(state: State) -> dict:
    return {}


def stub_retrieve(state: State) -> dict:
    return {"evidence": [{"n": 1, "chunk_id": "stub", "text": "stub", "link": ""}]}


def stub_rerank(state: State) -> dict:
    return {}


def stub_grade_evidence(state: State) -> dict:
    return {}


def stub_synthesize(state: State) -> dict:
    attempts = state.get("synth_attempts", 0) + 1
    return {"draft": f"STUB draft {attempts}", "synth_attempts": attempts}


def stub_verify(state: State) -> dict:
    return {"verdict": {"ok": True, "reason": ""}}


def stub_respond(state: State) -> dict:
    return {"answer": f"{state['draft']}\n\nFonte: CVM"}


# --- builder -----------------------------------------------------------------


def build_graph(
    llm: FakeLLM | None = None,
    verify_fn: VerifyFn | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Compile the graph. `llm` scripts `classify`; `verify_fn` replaces the always-ok stub."""

    def classify(state: State) -> dict:
        if llm is None:
            return {"intent": "numeric"}
        intent = llm.invoke(state["question"]).strip()
        if intent not in INTENTS:
            raise ValueError(f"unknown intent {intent!r}")
        return {"intent": intent}

    def verify(state: State) -> dict:
        return {"verdict": verify_fn(state)} if verify_fn else stub_verify(state)

    g = StateGraph(State)
    g.add_node("classify", classify)
    g.add_node("resolve_company", stub_resolve_company)
    g.add_node("ask_user", stub_ask_user)
    g.add_node(
        "route", lambda state: {}
    )  # a pass-through so the conditional edge has a source
    g.add_node("plan_metrics", stub_plan_metrics)
    g.add_node("get_metric", stub_get_metric)
    g.add_node("sanity_check", stub_sanity_check)
    g.add_node("retrieve", stub_retrieve)
    g.add_node("rerank", stub_rerank)
    g.add_node("grade_evidence", stub_grade_evidence)
    g.add_node("synthesize", stub_synthesize)
    g.add_node("verify", verify)
    g.add_node("respond", stub_respond)

    g.add_edge(START, "classify")
    g.add_edge("classify", "resolve_company")
    g.add_conditional_edges("resolve_company", after_resolve, ["ask_user", "route"])
    g.add_edge("ask_user", "resolve_company")
    g.add_conditional_edges("route", route, ["plan_metrics", "retrieve"])
    g.add_conditional_edges("plan_metrics", fan_out, ["get_metric"])
    g.add_edge("get_metric", "sanity_check")
    g.add_edge("retrieve", "rerank")
    g.add_edge("rerank", "grade_evidence")
    g.add_edge("sanity_check", "synthesize")
    g.add_edge("grade_evidence", "synthesize")
    g.add_edge("synthesize", "verify")
    g.add_conditional_edges("verify", after_verify, ["synthesize", "respond"])
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer)


def mermaid() -> str:
    """The diagram, drawn from the compiled graph itself (so it cannot drift from the code)."""
    return build_graph().get_graph().draw_mermaid()
