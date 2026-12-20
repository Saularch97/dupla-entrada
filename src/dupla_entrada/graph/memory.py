"""Long-term memory commands: the watchlist (card F3-08).

"Acompanhe a Petrobras" is a command, not a question: it writes to the Store under
("user", user_id, "watchlist") and is answered without the graph. The Store crosses conversations
(threads), unlike the checkpointer. An ambiguous name asks for a more specific one instead of
guessing (RN-02).
"""

import re
from typing import Literal

from langgraph.store.base import BaseStore

from dupla_entrada.entities.resolve import Ambiguous, NotFound, Resolved
from dupla_entrada.graph.resolve import Resolver, alias_key

Action = Literal["add", "remove", "list"]
_ADD = re.compile(
    r"^\s*(?:acompanh(?:e|ar)|siga|seguir|monitore)\s+(?:a|o|as|os)?\s*(?P<name>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
_REMOVE = re.compile(
    r"^\s*(?:pare de acompanhar|remova|tire)\s+(?:a|o|as|os)?\s*(?P<name>.+?)(?:\s+da minha lista)?\s*[.!]?\s*$",
    re.IGNORECASE,
)
_LIST = re.compile(
    r"^\s*(?:o que eu acompanho|minha lista|quais empresas eu acompanho|minha watchlist)\s*\??\s*$",
    re.IGNORECASE,
)


def watchlist_namespace(user_id: str) -> tuple[str, str, str]:
    return ("user", user_id, "watchlist")


def parse_command(question: str) -> tuple[Action, str | None] | None:
    if _LIST.match(question):
        return ("list", None)
    if m := _REMOVE.match(question):
        return ("remove", m["name"].strip())
    if m := _ADD.match(question):
        return ("add", m["name"].strip())
    return None


def watched(store: BaseStore, user_id: str) -> list[dict]:
    return sorted(
        (i.value for i in store.search(watchlist_namespace(user_id))),
        key=lambda v: v["name"],
    )


def handle(
    question: str, user_id: str, store: BaseStore, resolver: Resolver
) -> str | None:
    """The reply to a watchlist command, or None when the question is not one."""
    command = parse_command(question)
    if command is None:
        return None
    action, name = command
    if action == "list":
        items = watched(store, user_id)
        return (
            "Você acompanha: " + ", ".join(i["name"] for i in items) + "."
            if items
            else "Sua lista de acompanhamento está vazia."
        )
    decision = resolver(name or "")
    if isinstance(decision, NotFound):
        return f"Não encontrei “{name}” entre as empresas da base."
    if isinstance(decision, Ambiguous):
        options = "; ".join(c.name for c in decision.candidates)
        return (
            f"“{name}” pode ser mais de uma empresa ({options}). Diga o nome completo."
        )
    assert isinstance(decision, Resolved)
    company = decision.candidate
    key = alias_key(str(company.cvm_code))
    if action == "add":
        store.put(
            watchlist_namespace(user_id),
            key,
            {"cvm_code": company.cvm_code, "name": company.name},
        )
        return f"Pronto: vou acompanhar {company.name}."
    store.delete(watchlist_namespace(user_id), key)
    return f"{company.name} saiu da sua lista."
