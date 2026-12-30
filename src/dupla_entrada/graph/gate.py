"""The Jev gate: a fast second opinion that can only shortcut a refusal (used by `classify`).

Jev (TypeSafe's "System One" model) returns a probability per label instead of text, so it can
pick `intent` but cannot extract companies or years. It therefore runs IN PARALLEL with the LLM:

  * Jev answers first with P(out_of_scope) >= threshold: refuse now, do not wait for the LLM.
  * Anything else (in scope, not confident, slower than the LLM, or an error): the LLM decides.

Trade-off: refusals get faster, but nothing gets cheaper (the LLM call was already started and
still finishes), and a second provider sees the question. A false refusal is the only way the
gate can change an answer for the worse, so the threshold is chosen on dev by that number.
"""

import contextvars
import logging
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

import httpx

from dupla_entrada.graph.classify_labels import INTENTS, REASONS

log = logging.getLogger(__name__)

DIRECT_URL = "https://api.typesafe.ai/v1/systemone"
GATEWAY_URL = "https://ai-gateway.vercel.sh/typesafe/v1/systemone"
DIRECT_MODEL = "jev-1.14.0"  # pinned: aliases such as jev-latest move
GATEWAY_MODEL = "typesafe-ai/jev"
TIMEOUT = 3.0  # seconds; a slower gate is useless, the LLM will have answered

INSTRUCTIONS = (
    "Classifique a pergunta de um usuário de um sistema que responde sobre empresas listadas "
    "na bolsa brasileira."
)
REASON_INSTRUCTIONS = "Se a pergunta estiver fora do escopo, qual é o motivo?"


@dataclass(frozen=True)
class GateDecision:
    intent: str
    p_out_of_scope: float
    refusal_reason: str


Gate = Callable[[str], GateDecision]


def build_request(text: str, model: str) -> dict:
    return {
        "model": model,
        "state": text,
        "questions": {
            "intent": {"type": "choice", "instructions": INSTRUCTIONS, "criteria": INTENTS},
            "reason": {"type": "choice", "instructions": REASON_INSTRUCTIONS, "criteria": REASONS},
        },
    }  # fmt: skip


def parse_response(body: dict) -> GateDecision:
    intent, reason = body["answers"]["intent"], body["answers"]["reason"]
    return GateDecision(
        intent=intent["choice"],
        p_out_of_scope=float(intent["probabilities"]["out_of_scope"]),
        refusal_reason=reason["choice"],
    )


def should_refuse(decision: GateDecision, threshold: float) -> bool:
    return decision.intent == "out_of_scope" and decision.p_out_of_scope >= threshold


class JevClient:
    def __init__(self, url: str, model: str, api_key: str, client: httpx.Client | None = None):  # fmt: skip
        self.url, self.model = url, model
        self.client = client or httpx.Client(timeout=TIMEOUT)
        self.headers = {"Authorization": f"Bearer {api_key}"}

    def __call__(self, text: str) -> GateDecision:
        response = self.client.post(
            self.url, json=build_request(text, self.model), headers=self.headers
        )
        response.raise_for_status()
        return parse_response(response.json())


def make_gate(typesafe_key: str | None, gateway_key: str | None) -> JevClient | None:
    """The direct API if there is a TypeSafe key, else Vercel's gateway, else no gate."""
    if typesafe_key:
        return JevClient(DIRECT_URL, DIRECT_MODEL, typesafe_key)
    if gateway_key:
        return JevClient(GATEWAY_URL, GATEWAY_MODEL, gateway_key)
    return None


_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="gate")


def _submit(fn: Callable, *args):
    # a new thread starts with an empty context: without the copy the trace is lost
    return _pool.submit(contextvars.copy_context().run, fn, *args)


def run_gated(llm_call: Callable, gate: Gate, text: str, threshold: float):
    """Race both. Returns `(llm_result, None)` or `(None, decision)` when the gate refused.

    The abandoned LLM call is not cancelled (a running thread cannot be): it finishes in the
    background and its tokens still count against the daily budget.
    """
    llm = _submit(llm_call)
    jev = _submit(gate, text)
    wait([llm, jev], return_when=FIRST_COMPLETED)
    if not llm.done():
        try:
            decision = jev.result()
        except Exception as error:  # noqa: BLE001 - fail open: the gate is optional
            log.warning("jev gate failed: %s", type(error).__name__)
        else:
            if should_refuse(decision, threshold):
                return None, decision
    return llm.result(), None
