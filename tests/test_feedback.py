"""Tester feedback: the endpoint, the table (isolated schema) and the review flow."""

import runpy
import sys
import uuid
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from test_api import make_backend, parse

from dupla_entrada.api.limits import RateLimiter
from dupla_entrada.api.main import create_app, remember_trace
from dupla_entrada.config import settings
from dupla_entrada.evals.regression import ScoreRow, flag_reason
from dupla_entrada.feedback import (
    build_feedback,
    decide,
    included,
    list_feedback,
    save,
)
from dupla_entrada.observability import record_user_feedback


async def with_app(backend, scenario):
    app = create_app(lambda: backend)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as client,
    ):
        await scenario(client)


async def ask(client, question, thread="f1"):
    response = await client.post(
        "/ask", json={"question": question, "thread_id": thread}
    )
    return dict(parse(response.text))["answer"]


def recording_backend():
    backend, saved = make_backend(), []
    backend.save_feedback = saved.append
    return backend, saved


async def test_feedback_saves_the_rated_turn_not_the_latest_one():
    backend, saved = recording_backend()

    async def scenario(client):
        first = await ask(client, "primeira pergunta")
        await ask(client, "segunda pergunta")
        response = await client.post(
            "/feedback",
            json={
                "thread_id": "f1",
                "answer_id": first["answer_id"],
                "rating": -1,
                "comment": "  errado  ",
                # a client cannot plant its own text: extra fields are ignored
                "answer": "texto plantado",
            },
        )
        assert response.status_code == 204

    await with_app(backend, scenario)
    (row,) = saved
    assert row.question == "primeira pergunta" and row.rating == -1
    assert row.comment == "errado" and row.answer.endswith("Fonte: CVM")
    assert row.status == "answered" and row.trace_id is None


async def test_feedback_rejects_unknown_answers_and_bad_input():
    backend, saved = recording_backend()

    async def scenario(client):
        answer = await ask(client, "uma pergunta")
        good = {"thread_id": "f1", "answer_id": answer["answer_id"], "rating": 1}
        for change, code in (
            ({"answer_id": str(uuid.uuid4())}, 404),
            ({"thread_id": "outra"}, 404),
            ({"rating": 0}, 422),
            ({"comment": "a" * 1001}, 422),
        ):
            response = await client.post("/feedback", json=good | change)
            assert response.status_code == code, change

    await with_app(backend, scenario)
    assert saved == []


async def test_feedback_has_its_own_rate_limit_and_can_be_off():
    backend, _ = recording_backend()
    backend.feedback_limiter = RateLimiter(1)

    async def limited(client):
        answer = await ask(client, "uma pergunta")
        body = {"thread_id": "f1", "answer_id": answer["answer_id"], "rating": 1}
        assert (await client.post("/feedback", json=body)).status_code == 204
        assert (await client.post("/feedback", json=body)).status_code == 429

    async def off(client):
        body = {"thread_id": "f1", "answer_id": "x", "rating": 1}
        assert (await client.post("/feedback", json=body)).status_code == 503

    await with_app(backend, limited)
    await with_app(make_backend(), off)


async def test_the_trace_id_is_the_servers_never_the_clients():
    backend, saved = recording_backend()
    real = "a" * 32
    backend.callbacks = list

    async def scenario(client):
        answer = await ask(client, "uma pergunta", thread="f.1:x")
        assert "trace_id" not in answer
        # what a traced run leaves behind (the stub graph records no trace)
        config = {"callbacks": [SimpleNamespace(last_trace_id=real)]}
        remember_trace(backend, "f.1:x", answer["answer_id"], config)
        body = {"thread_id": "f.1:x", "answer_id": answer["answer_id"], "rating": 1}
        response = await client.post("/feedback", json=body | {"trace_id": "b" * 32})
        assert response.status_code == 204

    await with_app(backend, scenario)
    assert saved[0].trace_id == real


async def test_a_paused_question_cannot_be_rated():
    backend, saved = make_backend(ambiguous=True), []
    backend.save_feedback = saved.append

    async def scenario(client):
        await client.post("/ask", json={"question": "lucro do Itaú", "thread_id": "p1"})
        paused = backend.agent.get_state({"configurable": {"thread_id": "p1"}})
        body = {
            "thread_id": "p1",
            "answer_id": paused.config["configurable"]["checkpoint_id"],
            "rating": 1,
        }
        assert (await client.post("/feedback", json=body)).status_code == 404

    await with_app(backend, scenario)
    assert saved == []


async def test_a_watchlist_reply_has_no_answer_to_rate():
    async def scenario(client):
        assert "answer_id" not in await ask(client, "Acompanhe a Petrobras")

    await with_app(make_backend(), scenario)


def test_personal_data_is_removed_before_saving():
    values = {"question": "sou x@y.com, qual o lucro?", "answer": "R$ 1,00"}
    built = build_feedback(values, "t1", "a1", 1, "CPF 123.456.789-00")
    assert built.question == "sou [email], qual o lucro?"
    assert built.comment == "CPF [cpf]"


def test_the_review_script_decides_and_exports(conn, monkeypatch, capsys, tmp_path):
    save(conn, row())
    (saved,) = list_feedback(conn)
    script = runpy.run_path("scripts/user_feedback.py")
    main = script["main"]
    monkeypatch.setitem(main.__globals__, "CANDIDATES", tmp_path / "c.jsonl")
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: nullcontext(conn))

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["user_feedback.py", *args])
        main()
        return capsys.readouterr().out

    assert "1 row(s)" in run("list")
    assert "include" in run("include", str(saved["id"]))
    assert "0 row(s)" in run("list")
    assert "1 case(s)" in run("export")
    assert f"feedback-{saved['id']}" in (tmp_path / "c.jsonl").read_text("utf-8")
    with pytest.raises(SystemExit, match="no feedback #999"):
        run("exclude", "999")


def test_a_bad_user_rating_is_flagged_for_review():
    assert flag_reason(ScoreRow("t", "user_feedback", 0)) == "user said wrong"
    assert flag_reason(ScoreRow("t", "user_feedback", 1)) is None


@pytest.fixture
def conn():
    name = f"test_{uuid.uuid4().hex[:12]}"
    try:
        connection = psycopg.connect(settings.database_url, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("database is not up")
    connection.execute(f"CREATE SCHEMA {name}")
    connection.execute(f"SET search_path = {name}")
    connection.execute(Path("sql/016_feedback.sql").read_text("utf-8"))
    try:
        yield connection
    finally:
        connection.execute(f"DROP SCHEMA {name} CASCADE")  # only this test's schema
        connection.close()


def row(answer_id="a1", rating=-1, comment="meu e-mail é x@y.com"):
    values = {
        "question": "Qual o lucro?",
        "answer": "R$ 1,00",
        "status": "answered",
        "sources": [{"version": 1}],
    }
    return build_feedback(values, "t1", answer_id, rating, comment)


def test_one_row_per_answer_and_a_changed_verdict_needs_review_again(conn):
    save(conn, row())
    (saved,) = list_feedback(conn)
    assert saved["sources"] == [{"version": 1}]
    assert decide(conn, saved["id"], "include") and not decide(conn, 999, "include")

    save(conn, row())  # the same click again keeps the decision
    assert list_feedback(conn) == []
    save(conn, row(rating=1))
    (changed,) = list_feedback(conn)
    assert changed["rating"] == 1 and changed["decision"] is None


def test_export_takes_only_included_rows_without_personal_data(conn):
    save(conn, row("a1"))
    save(conn, row("a2"))
    first = min(r["id"] for r in list_feedback(conn))
    decide(conn, first, "include")
    (case,) = included(conn)
    assert (
        case["id"] == f"feedback-{first}" and case["comment"] == "meu e-mail é [email]"
    )


def test_the_langfuse_score_is_redacted_and_never_raises(monkeypatch):
    import langfuse

    sent = []

    class Client:
        def create_score(self, **kwargs):
            sent.append(kwargs)
            raise ConnectionError("down")

    monkeypatch.setattr(langfuse, "get_client", lambda: Client())
    record_user_feedback([], "t" * 32, -1, None)  # tracing off: nothing is sent
    record_user_feedback([object()], "t" * 32, -1, "ver x@y.com")
    (score,) = sent
    assert score["value"] == 0 and score["comment"] == "ver [email]"
