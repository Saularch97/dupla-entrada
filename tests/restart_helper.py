"""Run by `test_persistence.py` in two separate processes to prove a pause survives a restart.

python tests/restart_helper.py start|resume <schema>
"""

import json
import sys

from langgraph.types import Command

from dupla_entrada.config import settings
from dupla_entrada.entities.resolve import Ambiguous, Candidate
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.persist import persistence
from dupla_entrada.graph.resolve import resolve_node

AMBIGUOUS = Ambiguous(
    (
        Candidate(1, "ITAUSA S.A.", 0.9, "trigram", True),
        Candidate(2, "ITAÚ UNIBANCO", 0.9, "trigram", True),
    )
)


def main(action: str, schema: str) -> None:
    config = {"configurable": {"thread_id": "t-restart", "user_id": "u"}}
    with persistence(settings.database_url, schema) as (saver, store):
        graph = build_graph(
            nodes={
                "classify": lambda s: {"intent": "numeric", "company_texts": ["Itaú"]},
                "resolve_company": resolve_node(lambda text: AMBIGUOUS),
            },
            checkpointer=saver,
            store=store,
        )
        if action == "start":
            out = graph.invoke({"question": "lucro do Itaú"}, config)
            print(json.dumps({"interrupt": out["__interrupt__"][0].value["kind"]}))
        else:
            out = graph.invoke(Command(resume=2), config)
            print(json.dumps({"entities": out["entities"], "status": out["status"]}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
