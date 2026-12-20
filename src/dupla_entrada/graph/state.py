"""State of the agent graph (card F3-01, spec section 6).

A `TypedDict` (not Pydantic): LangGraph merges node updates key by key, and a plain dict state is
the form its reducers work on without a validation step per node. Only `numeric_results` has a
reducer: the `Send` fan-out writes it from several `get_metric` tasks in the same step, and
without a reducer LangGraph raises `InvalidUpdateError` (see `scripts/warmup_langgraph.py`).
Every other key has exactly one writer per step: last value wins.
"""

import operator
from typing import Annotated, Literal, TypedDict

Intent = Literal["numeric", "textual", "mixed"]

MAX_VERIFY_RETRIES = (
    1  # spec: verify(fail, once) -> synthesize; RN-26 allows at most 2 loops
)


class MetricRequest(TypedDict):
    """One unit of numeric work, the payload of a `Send` (company x metric x period)."""

    cvm_code: int
    metric: str
    fiscal_year: int


class NumericResult(TypedDict):
    cvm_code: int
    metric: str
    fiscal_year: int
    value: str  # Decimal as text: never a float (rule: money is Decimal)
    provenance: str


class Evidence(TypedDict):
    n: int
    chunk_id: str
    text: str
    link: str


class Verdict(TypedDict):
    ok: bool
    reason: str


class State(TypedDict, total=False):
    question: str
    intent: Intent
    entities: list[dict]  # resolved companies
    ambiguous: bool  # resolve_company could not pick one: ask the user
    plan: list[MetricRequest]
    numeric_results: Annotated[
        list[NumericResult], operator.add
    ]  # merge of the Send results
    evidence: list[Evidence]
    draft: str
    verdict: Verdict
    synth_attempts: int  # how many times synthesize ran
    answer: str
