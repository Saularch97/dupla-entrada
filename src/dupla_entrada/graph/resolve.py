"""The `resolve_company` node: alias memory, then the F1-08 decision, then a human (cards F3-03, F3-08).

For each company text of the question:
  1. the user's saved alias in the Store (`("user", user_id, "aliases")`) wins;
  2. else `decide(...)` from F1-08: Resolved, NotFound, or Ambiguous;
  3. Ambiguous pauses the graph with `interrupt(...)`; the answer comes back through
     `Command(resume=<cvm_code>)` and the choice is saved as that user's alias.

**On resume the node runs again FROM THE TOP** (LangGraph replays it and `interrupt` returns the
saved answer). So everything before an `interrupt` must be a read, and every write after it must be
idempotent: here the lookups and `resolver` are reads and `store.put` of the same key is an
overwrite. The payload is plain JSON (strings, numbers, lists), as the checkpointer stores it.
"""

import re
import unicodedata
from collections.abc import Callable

from langchain_core.runnables import RunnableConfig
from langgraph.store.base import BaseStore
from langgraph.types import interrupt

from dupla_entrada.entities.resolve import Ambiguous, Decision, NotFound, Resolved
from dupla_entrada.graph.state import State

Resolver = Callable[[str], Decision]
ANONYMOUS = "anonymous"


def alias_key(text: str) -> str:
    """Accent-free, lower-case, single-spaced: "  Petróbras  S.A." and "petrobras s.a." match."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", plain).strip().lower()


def alias_namespace(user_id: str) -> tuple[str, str, str]:
    return ("user", user_id, "aliases")


def user_of(config: RunnableConfig) -> str:
    return str(config.get("configurable", {}).get("user_id", ANONYMOUS))


def options_of(decision: Ambiguous) -> list[dict]:
    return [
        {"cvm_code": c.cvm_code, "name": c.name, "is_active": c.is_active}
        for c in decision.candidates
    ]


def ask_which(text: str, options: list[dict]) -> int:
    """Pause until the user picks one of `options`; ask again if the answer is not one of them."""
    valid = {o["cvm_code"] for o in options}
    payload = {
        "kind": "choose_company",
        "question": f"Qual empresa você quer dizer com “{text}”?",
        "text": text,
        "options": options,
    }
    while True:
        choice = interrupt(payload)
        try:
            if int(choice) in valid:
                return int(choice)
        except (TypeError, ValueError):
            pass
        payload = {**payload, "error": f"{choice!r} não é uma das opções"}


def resolve_node(resolver: Resolver) -> Callable[..., dict]:
    def resolve_company(
        state: State, config: RunnableConfig, store: BaseStore | None = None
    ) -> dict:
        user = user_of(config)
        entities: list[dict] = []
        unresolved: list[str] = []
        notes: list[str] = []
        for text in state.get("company_texts", []):
            saved = store.get(alias_namespace(user), alias_key(text)) if store else None
            if saved is not None:
                entities.append(
                    {"cvm_code": saved.value["cvm_code"], "name": saved.value["name"]}
                )
                continue
            decision = resolver(text)
            if isinstance(decision, Resolved):
                entities.append(
                    {
                        "cvm_code": decision.candidate.cvm_code,
                        "name": decision.candidate.name,
                    }
                )
            elif isinstance(decision, NotFound):
                unresolved.append(text)
                if decision.matched:
                    notes.append(
                        f"“{text}” só correspondeu a {decision.matched.name}, uma empresa cancelada e sem "
                        "demonstrações na base; se você procura outra empresa, informe o nome completo."
                    )
            else:
                options = options_of(decision)
                code = ask_which(text, options)
                name = next(o["name"] for o in options if o["cvm_code"] == code)
                entities.append({"cvm_code": code, "name": name})
                if store:  # idempotent: the same key is overwritten if the node replays
                    store.put(
                        alias_namespace(user),
                        alias_key(text),
                        {"cvm_code": code, "name": name},
                    )
        update: dict = {
            "entities": entities,
            "unresolved": unresolved,
            "unresolved_notes": notes,
        }
        if not state.get("company_texts") and state.get("last_entities"):
            # a follow-up that names no company: keep talking about the previous one(s)
            update["entities"] = state["last_entities"]
            if not state.get("fiscal_years"):
                update["fiscal_years"] = state.get("last_fiscal_years", [])
        if update["entities"]:  # remembered for follow-ups such as "e o patrimônio?"
            update["last_entities"] = update["entities"]
            years = update.get("fiscal_years") or state.get("fiscal_years")
            if years:
                update["last_fiscal_years"] = years
        if unresolved and not entities:
            update["refusal_reason"] = "outside_universe"
        return update

    return resolve_company


def db_resolver(database_url: str) -> Resolver:
    """The real resolver: one short read-only connection per text."""
    import psycopg

    from dupla_entrada.entities.resolve import resolve

    def resolver(text: str) -> Decision:
        with psycopg.connect(database_url) as conn:
            return resolve(conn, text)

    return resolver
