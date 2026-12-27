"""Postgres checkpointer and Store (cards F3-07, F3-08): isolated schema per test."""

import json
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from langgraph.types import Command

from dupla_entrada.config import settings
from dupla_entrada.entities.resolve import Ambiguous, Candidate, NotFound, Resolved
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.memory import handle, parse_command, watched
from dupla_entrada.graph.persist import persistence
from dupla_entrada.graph.resolve import resolve_node


@pytest.fixture
def schema() -> Iterator[str]:
    name = f"test_{uuid.uuid4().hex[:12]}"
    try:
        admin = psycopg.connect(settings.database_url, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("database is not up")
    admin.execute(f"CREATE SCHEMA {name}")
    with persistence(settings.database_url, name, setup=True):
        pass
    try:
        yield name
    finally:
        admin.execute(f"DROP SCHEMA {name} CASCADE")  # only this test's schema
        admin.close()


def cand(code: int, name: str) -> Candidate:
    return Candidate(code, name, 1.0, "alias", True)


COMPANIES = {
    "Petrobras": Resolved(cand(9512, "PETROBRAS")),
    "Vale": Resolved(cand(4170, "VALE")),
}


def two_turn_graph(saver, store):
    def classify(state):
        q = state["question"]
        return {
            "intent": "numeric",
            "company_texts": [n for n in COMPANIES if n.lower() in q.lower()],
        }

    return build_graph(
        nodes={
            "classify": classify,
            "resolve_company": resolve_node(lambda text: COMPANIES[text]),
        },
        checkpointer=saver,
        store=store,
    )


def test_two_turns_in_one_thread_keep_the_company_and_do_not_leak_old_results(schema):
    config = {"configurable": {"thread_id": "conv-1", "user_id": "u"}}
    with persistence(settings.database_url, schema) as (saver, store):
        graph = two_turn_graph(saver, store)
        first = graph.invoke({"question": "lucro da Petrobras em 2025"}, config)
        second = graph.invoke(
            {"question": "e o patrimônio?"}, config
        )  # names no company
    assert first["entities"][0]["cvm_code"] == 9512
    assert second["entities"] == first["entities"]  # inherited from the previous turn
    assert len(second["numeric_results"]) == len(
        first["numeric_results"]
    )  # RESET: no accumulation
    assert second["question"] == "e o patrimônio?"


def test_history_is_stored_one_checkpoint_per_step(schema):
    config = {"configurable": {"thread_id": "conv-2", "user_id": "u"}}
    with persistence(settings.database_url, schema) as (saver, store):
        graph = two_turn_graph(saver, store)
        graph.invoke({"question": "lucro da Vale"}, config)
        history = list(graph.get_state_history(config))
    assert (
        len(history) > 5 and history[0].next == ()
    )  # newest first; the last one is finished


def test_a_pending_interrupt_survives_a_process_restart(schema):
    helper = Path(__file__).with_name("restart_helper.py")

    def run(action: str) -> dict:
        done = subprocess.run(
            [sys.executable, str(helper), action, schema],
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(done.stdout.strip().splitlines()[-1])

    assert run("start") == {"interrupt": "choose_company"}  # process 1 pauses and exits
    resumed = run(
        "resume"
    )  # process 2 never saw the question: everything comes from Postgres
    assert resumed["entities"][0]["cvm_code"] == 2 and resumed["status"] == "answered"


def test_alias_chosen_in_one_thread_is_remembered_in_another_with_the_postgres_store(
    schema,
):
    ambiguous = Ambiguous((cand(1, "ITAUSA"), cand(2, "ITAÚ UNIBANCO")))
    calls = []

    def resolver(text):
        calls.append(text)
        return ambiguous

    with persistence(settings.database_url, schema) as (saver, store):
        graph = build_graph(
            nodes={
                "classify": lambda s: {"intent": "numeric", "company_texts": ["Itaú"]},
                "resolve_company": resolve_node(resolver),
            },
            checkpointer=saver,
            store=store,
        )
        t1 = {"configurable": {"thread_id": "a", "user_id": "saulo"}}
        graph.invoke({"question": "x"}, t1)
        graph.invoke(Command(resume=2), t1)
        out = graph.invoke(
            {"question": "x"}, {"configurable": {"thread_id": "b", "user_id": "saulo"}}
        )
    assert (
        "__interrupt__" not in out
        and out["entities"][0]["cvm_code"] == 2
        and calls == ["Itaú", "Itaú"]
    )


def test_watchlist_commands_write_and_read_the_store(schema):
    def resolver(text):
        return {
            "Petrobras": COMPANIES["Petrobras"],
            "Itaú": Ambiguous((cand(1, "ITAUSA"), cand(2, "ITAÚ"))),
            "Zeta": NotFound(),
        }[text]

    with persistence(settings.database_url, schema) as (_saver, store):
        assert "acompanhar PETROBRAS" in handle(
            "Acompanhe a Petrobras", "saulo", store, resolver
        )
        assert "mais de uma empresa" in handle(
            "Acompanhe o Itaú", "saulo", store, resolver
        )
        assert "Não encontrei" in handle("acompanhe Zeta", "saulo", store, resolver)
        assert [w["cvm_code"] for w in watched(store, "saulo")] == [9512]
        assert "PETROBRAS" in handle("o que eu acompanho?", "saulo", store, resolver)
        assert watched(store, "other-user") == []  # per user
        assert "saiu da sua lista" in handle(
            "Remova a Petrobras da minha lista", "saulo", store, resolver
        )
        assert "vazia" in handle("minha lista", "saulo", store, resolver)
        assert handle("Qual o lucro da Petrobras?", "saulo", store, resolver) is None


def test_command_parsing():
    assert parse_command("Acompanhe a Petrobras") == ("add", "Petrobras")
    assert parse_command("pare de acompanhar a Vale") == ("remove", "Vale")
    assert parse_command("Qual o lucro?") is None


def test_a_question_still_works_after_the_server_closed_every_connection(schema):
    # what a database that sleeps when idle (Neon) does to the pool
    tag = f"pool_{schema}"
    separator = "&" if "?" in settings.database_url else "?"
    url = f"{settings.database_url}{separator}application_name={tag}"
    config = {"configurable": {"thread_id": "conv-drop", "user_id": "u"}}
    with persistence(url, schema) as (saver, store):
        graph = two_turn_graph(saver, store)
        graph.invoke({"question": "lucro da Petrobras em 2025"}, config)
        with psycopg.connect(settings.database_url, autocommit=True) as admin:
            dropped = admin.execute(
                "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity"
                " WHERE application_name = %s",
                (tag,),
            ).fetchall()
        second = graph.invoke({"question": "e o patrimônio?"}, config)
    assert dropped  # the pool did hold connections, and they were closed
    assert second["entities"][0]["cvm_code"] == 9512
