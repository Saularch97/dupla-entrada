"""resolve_company with interrupt (card F3-03) and the alias Store (F3-08, in-memory part)."""

from data_guard import needs_data
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from dupla_entrada.entities.resolve import Ambiguous, Candidate, NotFound, Resolved
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.resolve import alias_key, alias_namespace, resolve_node


def cand(code: int, name: str, score: float = 0.9) -> Candidate:
    return Candidate(code, name, score, "trigram", True)


class Resolver:
    """Counts calls: a read the node may repeat on resume."""

    def __init__(self, decisions: dict) -> None:
        self.decisions, self.calls = decisions, []

    def __call__(self, text: str):
        self.calls.append(text)
        return self.decisions[text]


class SpyStore(InMemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.puts: list[tuple] = []

    def put(self, namespace, key, value, *a, **kw):
        self.puts.append((namespace, key))
        return super().put(namespace, key, value, *a, **kw)


def graph_with(resolver, store=None, texts=("Itaú",)):
    return build_graph(
        nodes={
            "classify": lambda s: {"intent": "numeric", "company_texts": list(texts)},
            "resolve_company": resolve_node(resolver),
        },
        checkpointer=InMemorySaver(),
        store=store,
    )


def cfg(thread: str, user: str = "u1") -> dict:
    return {"configurable": {"thread_id": thread, "user_id": user}}


AMBIGUOUS = Ambiguous((cand(1, "ITAUSA S.A."), cand(2, "ITAÚ UNIBANCO HOLDING S.A.")))
INPUT = {"question": "lucro do Itaú"}


def test_resolved_company_needs_no_pause():
    resolver = Resolver({"Itaú": Resolved(cand(2, "ITAÚ UNIBANCO"))})
    out = graph_with(resolver).invoke(INPUT, cfg("a"))
    assert out["entities"] == [{"cvm_code": 2, "name": "ITAÚ UNIBANCO"}]
    assert "__interrupt__" not in out


def test_ambiguity_pauses_with_json_options_and_resumes_with_the_choice():
    graph = graph_with(Resolver({"Itaú": AMBIGUOUS}))
    paused = graph.invoke(INPUT, cfg("a"))
    payload = paused["__interrupt__"][0].value
    assert payload["kind"] == "choose_company"
    assert [o["cvm_code"] for o in payload["options"]] == [1, 2]
    assert graph.get_state(cfg("a")).next == (
        "resolve_company",
    )  # waiting inside the node
    done = graph.invoke(Command(resume=2), cfg("a"))
    assert done["entities"] == [{"cvm_code": 2, "name": "ITAÚ UNIBANCO HOLDING S.A."}]
    assert done["status"] == "answered"


def test_an_invalid_choice_asks_again():
    graph = graph_with(Resolver({"Itaú": AMBIGUOUS}))
    graph.invoke(INPUT, cfg("a"))
    again = graph.invoke(Command(resume=999), cfg("a"))
    assert "não é uma das opções" in again["__interrupt__"][0].value["error"]
    assert graph.invoke(Command(resume="1"), cfg("a"))["entities"][0]["cvm_code"] == 1


def test_the_node_reruns_from_the_top_on_resume_but_has_no_write_before_the_interrupt():
    resolver, store = Resolver({"Itaú": AMBIGUOUS}), SpyStore()
    graph = graph_with(resolver, store)
    graph.invoke(INPUT, cfg("a"))
    assert (
        resolver.calls == ["Itaú"] and store.puts == []
    )  # nothing written while paused
    graph.invoke(Command(resume=2), cfg("a"))
    assert resolver.calls == ["Itaú", "Itaú"]  # the node ran again from the start
    assert len(store.puts) == 1  # the write happens once, after the interrupt returned


def test_chosen_alias_is_remembered_across_threads_without_asking_again():
    store = SpyStore()
    resolver = Resolver({"Itaú": AMBIGUOUS})
    graph = graph_with(resolver, store)
    graph.invoke(INPUT, cfg("thread-1"))
    graph.invoke(Command(resume=2), cfg("thread-1"))
    out = graph.invoke(INPUT, cfg("thread-2"))  # another conversation, same user
    assert "__interrupt__" not in out and out["entities"][0]["cvm_code"] == 2
    assert (
        resolver.calls.count("Itaú") == 2
    )  # the second thread never reached the resolver


def test_aliases_are_per_user():
    store = SpyStore()
    graph = graph_with(Resolver({"Itaú": AMBIGUOUS}), store)
    graph.invoke(INPUT, cfg("t1", "alice"))
    graph.invoke(Command(resume=2), cfg("t1", "alice"))
    other = graph.invoke(INPUT, cfg("t2", "bob"))
    assert "__interrupt__" in other  # bob still has to choose


def test_alias_key_ignores_accents_case_and_spaces():
    assert alias_key("  Petróbras   S.A. ") == alias_key("petrobras s.a.")
    assert alias_namespace("u") == ("user", "u", "aliases")


def test_unknown_company_with_no_other_entity_refuses_as_outside_the_universe():
    graph = graph_with(Resolver({"Zeta": NotFound()}), texts=("Zeta",))
    out = graph.invoke(INPUT, cfg("a"))
    assert out["status"] == "refused" and out["refusal_reason"] == "outside_universe"
    assert out["unresolved"] == ["Zeta"]


@needs_data
def test_real_database_resolver_finds_petrobras():
    import psycopg
    import pytest

    from dupla_entrada.config import settings
    from dupla_entrada.graph.resolve import db_resolver

    try:
        decision = db_resolver(settings.database_url)("Petrobras")
    except psycopg.OperationalError:
        pytest.skip("database is not up")
    assert isinstance(decision, Resolved) and decision.candidate.cvm_code == 9512


def test_a_match_with_a_cancelled_company_is_refused_and_the_answer_names_it():
    from dupla_entrada.graph.answer import refuse_node

    dead = Candidate(
        19526, "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS", 1.0, "trigram", False
    )
    graph = build_graph(
        nodes={
            "classify": lambda s: {"intent": "numeric", "company_texts": ["Tesla"]},
            "resolve_company": resolve_node(
                Resolver({"Tesla": NotFound(matched=dead)})
            ),
            "refuse": refuse_node(),  # the real node: the stub would hide the text
        },
        checkpointer=InMemorySaver(),
    )

    out = graph.invoke(INPUT, cfg("a"))

    assert out["status"] == "refused" and out["refusal_reason"] == "outside_universe"
    assert "TESLA COMPANHIA SECURITIZADORA DE CRÉDITOS" in out["answer"]
    assert "cancelada" in out["answer"] and "Fonte: CVM" in out["answer"]
