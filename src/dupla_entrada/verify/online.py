"""Online evals: scores computed from the final state of a production run.

There is no expected answer in production, so these record what the app itself can tell: how the
run ended and whether the verifier accepted the model's draft. Pure: sending is done elsewhere.
"""

from typing import Literal, NamedTuple

from dupla_entrada.graph.answer import fact_line
from dupla_entrada.graph.state import State


class Score(NamedTuple):
    name: str
    value: float | str
    data_type: Literal["NUMERIC", "BOOLEAN", "CATEGORICAL"]


def scores_of(state: State) -> list[Score]:
    scores = [Score("status", state["status"], "CATEGORICAL")]
    # the topic of the question, to filter traces by; "unknown" keeps a run without one findable
    scores.append(Score("intent", state.get("intent") or "unknown", "CATEGORICAL"))
    if state["status"] == "refused" and state.get("refusal_reason"):
        scores.append(Score("refusal_reason", state["refusal_reason"], "CATEGORICAL"))

    # `synth_attempts` is reset every turn but `verdict` is not: without this check, a refusal
    # would report the verdict of the previous question in the same conversation.
    attempts = state.get("synth_attempts", 0)
    if attempts and not state.get("final"):  # a model draft was really checked
        passed = 1.0 if state["verdict"]["ok"] else 0.0
        scores.append(Score("verifier_passed", passed, "BOOLEAN"))
        scores.append(Score("synth_retries", float(attempts - 1), "NUMERIC"))
    return scores


class JudgeInput(NamedTuple):
    input: dict
    output: dict


def judge_input_of(state: State) -> JudgeInput | None:
    """What the faithfulness judge reads, or None when this run should not be judged.

    Only answers that use documents (textual, mixed) and that the user really got from the model:
    a fixed message or a blocked draft has nothing to judge.
    """
    if (
        state.get("intent") not in ("textual", "mixed")
        or state["status"] != "answered"
        or state.get("final")
        or not state.get("synth_attempts")
    ):
        return None
    facts = [
        fact_line(o["result"])
        for o in state.get("numeric_results", [])
        if o.get("result")
    ]
    return JudgeInput(
        input={
            "question": state["question"],
            "facts": facts,
            "evidence": [e["text"] for e in state.get("evidence", [])],
        },
        output={"answer": state["draft"]},
    )
