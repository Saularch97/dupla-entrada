"""Turn reviewed production answers into regression cases (the feedback loop).

traces -> select (low scores + a random sample) -> human review -> export -> replay

A case stores the exact user message `synthesize` sent to the model, so a replay tests the CURRENT
system prompt on the same facts and evidence. It does not exercise retrieval or `build_user_prompt`:
errors there need their own cases. Promoted cases are dev data, never part of a frozen test set.

Pure logic only; `scripts/feedback_loop.py` talks to Langfuse and to the model.
"""

import hashlib
import json
import random
import re
from collections.abc import Iterable
from typing import Any, NamedTuple

from pydantic import BaseModel

REVIEW_SCORE = "human_review"  # categorical: "correct" | "wrong", the comment says why
USER_SCORE = "user_feedback"  # a tester's click: 1 = useful, 0 = not
SIGNAL_SCORES = ("status", "verifier_passed", "faithful", USER_SCORE)
BAD_STATUSES = {"inconclusive", "unverified"}


class ScoreRow(NamedTuple):
    trace_id: str
    name: str
    value: Any


def flag_reason(score: ScoreRow) -> str | None:
    """Why this score says the answer deserves a look, or None."""
    if score.name == "status" and score.value in BAD_STATUSES:
        return f"status={score.value}"
    if score.name in ("verifier_passed", "faithful") and float(score.value) < 1:
        return f"{score.name} failed"
    if score.name == USER_SCORE and float(score.value) < 1:
        return "user said wrong"
    return None


def pick_traces(
    scores: Iterable[ScoreRow], sample: int, rng: random.Random
) -> list[tuple[str, str]]:
    """(trace_id, why): every flagged trace, plus `sample` random answered ones nobody flagged.

    The sample matters: a wrong answer can pass the verifier and the judge (case j31).
    """
    flagged: dict[str, str] = {}
    answered: set[str] = set()
    for score in scores:
        reason = flag_reason(score)
        if reason:
            flagged.setdefault(score.trace_id, reason)
        elif score.name == "status" and score.value == "answered":
            answered.add(score.trace_id)
    rest = sorted(answered - flagged.keys())
    chosen = rng.sample(rest, min(sample, len(rest)))
    return [*flagged.items(), *((trace_id, "random sample") for trace_id in chosen)]


_PERSONAL = (
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"), "[cpf]"),
    (re.compile(r"(?:\+55\s?)?\(\d{2}\)\s?9?\d{4}[-\s]?\d{4}"), "[telefone]"),
)


def redact(text: str) -> str:
    """Remove e-mails, CPFs and phone numbers: cases are committed to git. Names are NOT detected."""
    for pattern, placeholder in _PERSONAL:
        text = pattern.sub(placeholder, text)
    return text


class SynthesisCall(NamedTuple):
    system: str
    user: str
    answer: str


def _loaded(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def synthesis_call(observations: Iterable[Any]) -> SynthesisCall | None:
    """The last model call made by the `synthesize` node (a retry replaces the first answer)."""
    observations = list(observations)
    nodes = {o.id for o in observations if o.name == "synthesize"}
    calls = sorted(
        (
            o
            for o in observations
            if o.type == "GENERATION" and o.parent_observation_id in nodes
        ),
        key=lambda o: o.start_time,
    )
    if not calls:
        return None
    messages = _loaded(calls[-1].input)
    output = _loaded(calls[-1].output)
    try:
        by_role = {m["role"]: m["content"] for m in messages}
        content = _loaded(output["content"])
        answer = content["answer"] if isinstance(content, dict) else str(content)
        return SynthesisCall(by_role["system"], by_role["user"], answer)
    except (KeyError, TypeError):
        return None


class Case(BaseModel):
    id: str  # the trace id: exporting twice does not duplicate
    question: str
    user_prompt: str
    bad_answer: str
    reason: str  # the reviewer's comment
    system_sha: str  # which system prompt produced the bad answer
    reviewed_at: str
    forbidden: str | None = None  # optional regex, written by hand: the error itself


def build_case(
    trace_id: str,
    verdict: str,
    comment: str | None,
    call: SynthesisCall | None,
    reviewed_at: str,
) -> Case | None:
    """None when the reviewer marked it correct, or when no model wrote the answer."""
    if verdict != "wrong" or call is None:
        return None
    first_line = call.user.split("\n", 1)[0]
    return Case(
        id=trace_id,
        question=redact(first_line.removeprefix("Pergunta: ")),
        user_prompt=redact(call.user),
        bad_answer=redact(call.answer),
        reason=redact(comment or ""),
        system_sha=hashlib.sha256(call.system.encode()).hexdigest()[:12],
        reviewed_at=reviewed_at,
    )


def merge_cases(existing: list[Case], new: list[Case]) -> list[Case]:
    """Keep what is already in the file (it may carry a hand-written `forbidden`); add the rest."""
    known = {case.id for case in existing}
    added = {case.id: case for case in new if case.id not in known}
    return [*existing, *added.values()]


def recurred(case: Case, answer: str, judged_faithful: bool | None) -> bool:
    """Did the error come back? The hand-written pattern wins over the judge, which can miss it."""
    if case.forbidden:
        return re.search(case.forbidden, answer, re.IGNORECASE) is not None
    if judged_faithful is None:
        raise ValueError(f"case {case.id} needs a judge verdict or a `forbidden` regex")
    return not judged_faithful
