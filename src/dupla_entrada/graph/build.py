"""The agent graph (spec section 6). Every node starts as a STUB that writes fixed values.

Later cards replace one node at a time through `nodes={...}`, so the topology stays testable from
the first day and a real node can never change the wiring by accident.

    classify -(out_of_scope)-> refuse
             -(company_list)-> coverage
             -> resolve_company -> route -> numeric   plan_metrics -> [Send get_metric] -> sanity_check -+
                                         -> textual   textual_branch (a subgraph, F3-05) -------------+
                                                                                                        v
                                           synthesize (both lanes arrive in the same step) -> verify
                                                  ^----------(fail, once)--------------------|  `-> respond
"""

from collections.abc import Callable, Mapping
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore
from langgraph.types import Send

from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.state import (
    MAX_VERIFY_RETRIES,
    RESET,
    Intent,
    PlanItem,
    State,
    Verdict,
)

VerifyFn = Callable[[State], Verdict]
INTENTS: tuple[Intent, ...] = (
    "numeric",
    "textual",
    "mixed",
    "out_of_scope",
    "company_list",
)


# --- routers: pure functions of the state, no writes ------------------------------


def after_classify(state: State) -> str:
    if state["intent"] == "out_of_scope":
        return "refuse"
    if state["intent"] == "company_list":
        return "coverage"
    return "resolve_company"


def after_resolve(state: State) -> str:
    """A numeric question needs a company: without one there is nothing to look up."""
    needs_company = state["intent"] in ("numeric", "mixed")
    if needs_company and not state.get("entities"):
        return "refuse"
    return "route"


def route(state: State) -> list[str]:
    """Where the question goes. `mixed` starts both branches in the same step."""
    intent = state["intent"]
    if intent == "numeric":
        return ["plan_metrics"]
    if intent == "textual":
        return ["textual_branch"]
    return ["plan_metrics", "textual_branch"]


def fan_out(state: State) -> list[Send]:
    """One `get_metric` task per planned (company, metric, period). An empty plan still sends one
    task (with no request): it comes back as a typed error, so `sanity_check` and `synthesize` run."""
    plan = state.get("plan") or []
    if not plan:
        return [Send("get_metric", {"request": None})]
    return [Send("get_metric", {"request": item}) for item in plan]


def after_verify(state: State) -> str:
    """Retry synthesize once on a failed verdict, then give up and respond."""
    if state["verdict"]["ok"]:
        return "respond"
    return "synthesize" if state["synth_attempts"] <= MAX_VERIFY_RETRIES else "respond"


PER_TURN_DEFAULTS: dict = {
    "company_texts": [], "fiscal_years": [], "refusal_reason": None, "entities": [], "unresolved": [], "unresolved_notes": [], "plan": [],
    "plan_rejected": [], "sanity_warnings": [], "evidence": [], "evidence_ok": False, "draft": "", "final": False,
    "citations": [], "sources": [], "feedback": [], "synth_attempts": 0, "status": "answered", "answer": "",
}  # fmt: skip


def start_turn(state: State) -> dict:
    """First node of every turn. A checkpointed thread keeps the previous turn's state, so every
    per-turn key is reset here; only `last_entities` / `last_fiscal_years` carry over on purpose."""
    return {**PER_TURN_DEFAULTS, "numeric_results": [RESET]}


# --- stub nodes (write fixed values) ---------------------------------------------


def stub_refuse(state: State) -> dict:
    return {"status": "refused", "answer": "STUB refusal"}


def stub_resolve_company(state: State) -> dict:
    return {"entities": [{"cvm_code": 9512, "name": "STUB"}], "unresolved": []}


def stub_plan_metrics(state: State) -> dict:
    plan: list[PlanItem] = [
        {"cvm_code": 9512, "metric": "net_income", "fiscal_year": 2025},
        {"cvm_code": 9512, "metric": "equity", "fiscal_year": 2025},
    ]
    return {"plan": plan}


def stub_get_metric(payload: dict) -> dict:
    """Receives the `Send` payload (not the graph state)."""
    request = payload["request"]
    return {
        "numeric_results": [
            {"request": request, "result": {"value": "STUB"}, "error": None}
        ]
    }


def stub_sanity_check(state: State) -> dict:
    return {}


def stub_textual_branch(state: State) -> dict:
    ev = {"n": 1, "chunk_id": "stub", "text": "stub", "link": "", "label": "stub"}
    return {"evidence": [ev], "evidence_ok": True}


def stub_synthesize(state: State) -> dict:
    attempts = state.get("synth_attempts", 0) + 1
    return {"draft": f"STUB draft {attempts}", "synth_attempts": attempts}


def stub_verify(state: State) -> dict:
    return {"verdict": {"ok": True, "reason": ""}}


def stub_respond(state: State) -> dict:
    return {"status": "answered", "answer": f"{state['draft']}\n\nFonte: CVM"}


def stub_coverage(state: State) -> dict:
    return {"status": "answered", "answer": "STUB company list\n\nFonte: CVM"}


STUBS: dict[str, Callable[..., dict]] = {
    "resolve_company": stub_resolve_company,
    "plan_metrics": stub_plan_metrics,
    "get_metric": stub_get_metric,
    "sanity_check": stub_sanity_check,
    "textual_branch": stub_textual_branch,
    "synthesize": stub_synthesize,
    "respond": stub_respond,
    "refuse": stub_refuse,
    "coverage": stub_coverage,
}


# --- builder -----------------------------------------------------------------


def build_graph(
    llm: FakeLLM | None = None,
    verify_fn: VerifyFn | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    nodes: Mapping[str, Callable[..., Any]] | None = None,
    store: BaseStore | None = None,
) -> CompiledStateGraph:
    """Compile the graph. `nodes` replaces stubs by name; `llm` scripts the stub `classify`;
    `verify_fn` replaces the always-ok stub `verify`."""
    impl = {**STUBS, **(nodes or {})}

    def classify_stub(state: State) -> dict:
        if llm is None:
            return {"intent": "numeric"}
        intent = llm.invoke(state["question"]).strip()
        if intent not in INTENTS:
            raise ValueError(f"unknown intent {intent!r}")
        return {"intent": intent}

    def verify_stub(state: State) -> dict:
        return {"verdict": verify_fn(state)} if verify_fn else stub_verify(state)

    g = StateGraph(State)
    g.add_node("start_turn", start_turn)
    g.add_node("classify", (nodes or {}).get("classify", classify_stub))
    g.add_node("resolve_company", impl["resolve_company"])
    g.add_node(
        "route", lambda state: {}
    )  # a pass-through so the conditional edge has a source
    g.add_node("plan_metrics", impl["plan_metrics"])
    g.add_node("get_metric", impl["get_metric"])
    g.add_node("sanity_check", impl["sanity_check"])
    g.add_node("textual_branch", impl["textual_branch"])
    g.add_node("synthesize", impl["synthesize"])
    # The textual lane is padded to the numeric lane's length (plan, get_metric, sanity = 3 steps)
    # so a mixed question reaches `synthesize` in ONE step. LangGraph's `defer=True` is not a join:
    # it ran `synthesize` early and broke the verify loop (measured, see tests).
    g.add_node("align_1", lambda state: {})
    g.add_node("align_2", lambda state: {})
    g.add_node("verify", (nodes or {}).get("verify", verify_stub))
    g.add_node("respond", impl["respond"])
    g.add_node("refuse", impl["refuse"])
    g.add_node("coverage", impl["coverage"])

    g.add_edge(START, "start_turn")
    g.add_edge("start_turn", "classify")
    g.add_conditional_edges(
        "classify", after_classify, ["resolve_company", "refuse", "coverage"]
    )
    g.add_conditional_edges("resolve_company", after_resolve, ["route", "refuse"])
    g.add_conditional_edges("route", route, ["plan_metrics", "textual_branch"])
    g.add_conditional_edges("plan_metrics", fan_out, ["get_metric"])
    g.add_edge("get_metric", "sanity_check")
    g.add_edge("sanity_check", "synthesize")
    g.add_edge("textual_branch", "align_1")
    g.add_edge("align_1", "align_2")
    g.add_edge("align_2", "synthesize")
    g.add_edge("synthesize", "verify")
    g.add_conditional_edges("verify", after_verify, ["synthesize", "respond"])
    g.add_edge("respond", END)
    g.add_edge("refuse", END)
    g.add_edge("coverage", END)
    return g.compile(checkpointer=checkpointer, store=store)


def mermaid() -> str:
    """The diagram, drawn from the compiled graph itself (so it cannot drift from the code)."""
    return build_graph().get_graph().draw_mermaid()
