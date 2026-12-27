"""API (card F3-09): events, resume, validation. The graph is the stub graph, in memory."""

import json

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from dupla_entrada.api.main import Backend, create_app, sse, word_groups
from dupla_entrada.entities.resolve import Ambiguous, Candidate, Resolved
from dupla_entrada.graph.build import build_graph
from dupla_entrada.graph.resolve import resolve_node


def cand(code, name):
    return Candidate(code, name, 1.0, "alias", True)


def make_backend(ambiguous: bool = False) -> Backend:
    decision = (
        Ambiguous((cand(1, "ITAUSA"), cand(2, "ITAÚ UNIBANCO")))
        if ambiguous
        else Resolved(cand(9512, "PETROBRAS"))
    )
    store = InMemoryStore()
    graph = build_graph(
        nodes={
            "classify": lambda s: {"intent": "textual", "company_texts": ["x"]},
            "resolve_company": resolve_node(lambda t: decision),
        },
        checkpointer=InMemorySaver(),
        store=store,
    )
    return Backend(graph, store, lambda text: Resolved(cand(9512, "PETROBRAS")))


def parse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append(
            (name.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        )
    return events


@pytest.fixture
async def client():
    app = create_app(lambda: make_backend())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c,
    ):
        yield c


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}


async def test_ask_streams_start_steps_evidence_tokens_and_the_final_answer(client):
    response = await client.post(
        "/ask", json={"question": "o que anunciou?", "thread_id": "t1"}
    )
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = parse(response.text)
    names = [n for n, _ in events]
    assert (
        names[0] == "start"
        and events[0][1]["thread_id"] == "t1"
        and names[-1] == "done"
    )
    assert (
        names.index("step")
        < names.index("evidence")
        < names.index("token")
        < names.index("answer")
    )
    steps = [d["node"] for n, d in events if n == "step"]
    assert (
        steps[:3] == ["start_turn", "classify", "resolve_company"]
        and "synthesize" in steps
    )
    answer = dict(events)["answer"]
    assert answer["status"] == "answered" and answer["answer"].endswith("Fonte: CVM")
    assert "".join(d["text"] for n, d in events if n == "token") == answer["answer"]


async def test_a_thread_id_is_generated_when_missing_and_differs_per_call(client):
    a = parse((await client.post("/ask", json={"question": "pergunta um"})).text)[0][1][
        "thread_id"
    ]
    b = parse((await client.post("/ask", json={"question": "pergunta dois"})).text)[0][
        1
    ]["thread_id"]
    assert a != b and len(a) == 32


async def test_interrupt_event_then_resume_finishes_the_answer():
    app = create_app(lambda: make_backend(ambiguous=True))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c,
    ):
        first = parse(
            (
                await c.post(
                    "/ask", json={"question": "lucro do Itaú", "thread_id": "t2"}
                )
            ).text
        )
        names = [n for n, _ in first]
        assert (
            "interrupt" in names
            and "answer" not in names
            and dict(first)["done"] == {"paused": True}
        )
        options = dict(first)["interrupt"]["payload"]["options"]
        assert [o["cvm_code"] for o in options] == [1, 2]
        second = parse(
            (await c.post("/resume", json={"thread_id": "t2", "choice": 2})).text
        )
        assert dict(second)["answer"]["status"] == "answered"
        assert (
            await c.post("/resume", json={"thread_id": "t2", "choice": 2})
        ).status_code == 409


async def test_watchlist_command_is_answered_without_the_graph(client):
    events = parse(
        (
            await client.post(
                "/ask", json={"question": "Acompanhe a Petrobras", "user_id": "u1"}
            )
        ).text
    )
    assert [n for n, _ in events] == [
        "start",
        "answer",
        "done",
    ] and "PETROBRAS" in events[1][1]["answer"]


async def test_invalid_requests_are_rejected_before_the_graph(client):
    assert (await client.post("/ask", json={"question": "x"})).status_code == 422
    assert (await client.post("/ask", json={"question": "a" * 1001})).status_code == 422
    assert (
        await client.post("/ask", json={"question": "ok ok", "thread_id": "bad id!"})
    ).status_code == 422


async def test_a_failing_graph_ends_the_stream_with_an_error_event():
    backend = make_backend()
    backend.agent = type(
        "Broken",
        (),
        {"stream": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))},
    )()
    app = create_app(lambda: backend)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c,
    ):
        events = parse(
            (await c.post("/ask", json={"question": "pergunta qualquer"})).text
        )
    assert [n for n, _ in events] == ["start", "error", "done"] and events[1][1][
        "type"
    ] == "RuntimeError"
    assert "boom" not in events[1][1]["message"]  # internals never reach the visitor


def test_sse_framing_and_word_groups():
    assert sse("x", {"a": "ç"}) == 'event: x\ndata: {"a": "ç"}\n\n'
    assert (
        "".join(word_groups("um dois três quatro cinco")) == "um dois três quatro cinco"
    )
    assert len(list(word_groups("a b c d e f g h i"))) == 3
