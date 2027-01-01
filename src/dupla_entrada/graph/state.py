"""State of the agent graph (spec section 6).

A `TypedDict` (not Pydantic): LangGraph merges node updates key by key, and a plain dict state is
the form its reducers work on without a validation step per node. Only `numeric_results` has a
reducer: the `Send` fan-out writes it from several `get_metric` tasks in the same step, and
without a reducer LangGraph raises `InvalidUpdateError` (see `scripts/warmup_langgraph.py`).
Every other key has exactly one writer per step: last value wins.
"""

from typing import Annotated, Literal, TypedDict

Intent = Literal["numeric", "textual", "mixed", "out_of_scope", "company_list"]
RefusalReason = Literal[
    "investment_advice",  # "devo comprar?", "vale a pena?"
    "quote",  # prices and quotes (the system has no market data)
    "outside_universe",  # company or topic not covered
    "unsupported_plan",  # insurers, credit companies (D-04) or a metric the plan type lacks (RN-10)
    "no_data",  # period without data
    "other",
]
Status = Literal["answered", "inconclusive", "refused", "unverified"]

MAX_VERIFY_RETRIES = (
    1  # spec: verify(fail, once) -> synthesize; RN-26 allows at most 2 loops
)


class PlanItem(TypedDict, total=False):
    """One unit of numeric work, the payload of a `Send` (company x metric x period)."""

    cvm_code: int
    metric: str
    fiscal_year: int
    base_metric: str | None  # only for yoy_growth: the metric whose growth is asked
    auto: (
        bool  # added by code to compare years (graph/change.py), not asked by the user
    )


class MetricOutcome(TypedDict, total=False):
    """What one `get_metric` task brings back: a result (tool JSON) or a typed error, never both."""

    request: PlanItem
    result: dict | None
    error: dict | None
    warnings: list[str]


class Verdict(TypedDict):
    ok: bool
    reason: str


RESET: MetricOutcome = {"__reset__": True}  # type: ignore[typeddict-item]


def merge_results(
    left: list[MetricOutcome] | None, right: list[MetricOutcome]
) -> list[MetricOutcome]:
    """Reducer of `numeric_results`: concatenate the `Send` results, except a RESET marker, which
    starts the list over. A checkpointed thread keeps its state between turns, so without a reset the
    results of turn 1 would leak into the answer of turn 2."""
    if right and right[0].get("__reset__"):
        return list(right[1:])
    return [*(left or []), *right]


class State(TypedDict, total=False):
    question: str
    intent: Intent
    company_texts: list[str]  # what the user wrote for each company
    fiscal_years: list[int]
    refusal_reason: RefusalReason | None
    entities: list[dict]  # resolved companies: {"cvm_code", "name"}
    unresolved: list[str]  # company texts nobody matched
    unresolved_notes: list[
        str
    ]  # why a text was refused when it matched a cancelled company with no filings
    plan: list[PlanItem]
    plan_rejected: list[
        dict
    ]  # items the deterministic validation refused: {"item", "reason"}
    numeric_results: Annotated[
        list[MetricOutcome], merge_results
    ]  # merge of the Send results
    evidence: list[dict]  # numbered passages: n, chunk_id, text, link, label
    evidence_ok: bool  # grade_evidence: enough evidence to answer
    draft: str
    final: bool  # the draft is a deterministic message (no LLM): nothing to verify
    sources: list[dict]  # provenance of the numbers in the answer (RN-11)
    citations: list[dict]
    verdict: Verdict
    feedback: list[
        str
    ]  # what the verifier objected to, fed back to the next synthesize
    synth_attempts: int  # how many times synthesize ran
    status: Status
    answer: str
    last_entities: list[dict]  # survives turns: "e o patrimônio?" keeps the company
    last_fiscal_years: list[int]
