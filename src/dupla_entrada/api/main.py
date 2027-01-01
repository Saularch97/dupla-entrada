"""HTTP API with Server-Sent Events (card F3-09).

    POST /ask     {question, thread_id?, user_id?}      -> SSE stream
    POST /resume  {thread_id, user_id?, choice}         -> SSE stream (answers an `interrupt`)
    POST /feedback {thread_id, answer_id, rating, comment?} -> 204
    GET  /health

Events: `start` (thread id), `step` (a node finished), `evidence` (passages found), `interrupt`
(the user must choose), `token` (a piece of the final answer), `answer` (final text, status,
citations, sources with provenance, and the `answer_id` that `/feedback` needs), `error`, `done`.

**Tokens are streamed AFTER verification**, never while the model writes: a draft whose numbers fail
the verifier must not reach the user, so the verified text is cut into word groups at the end.
The steps and evidence events are what arrives incrementally while the agent works.
`thread_id` comes from the client per conversation (or is generated), never a global.
"""

import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from dupla_entrada.api.limits import DailyBudget, RateLimiter, client_key
from dupla_entrada.feedback import Feedback, build_feedback
from dupla_entrada.graph.agent import run_config
from dupla_entrada.graph.memory import handle as handle_watchlist
from dupla_entrada.graph.resilient import (
    BUDGET_MESSAGE,
    UNAVAILABLE,
    BudgetExceeded,
    LLMUnavailable,
    ResilientLLM,
)
from dupla_entrada.observability import record_scores, record_user_feedback

TOKEN_WORDS = 4
GENERIC_ERROR = "Não consegui processar a pergunta. Tente novamente em instantes."


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    thread_id: str | None = Field(default=None, max_length=100, pattern=r"^[\w.:-]+$")
    user_id: str = Field(default="anonymous", max_length=100, pattern=r"^[\w.:@-]+$")


class ResumeRequest(BaseModel):
    thread_id: str = Field(max_length=100, pattern=r"^[\w.:-]+$")
    user_id: str = Field(default="anonymous", max_length=100, pattern=r"^[\w.:@-]+$")
    choice: int = Field(description="cvm_code picked from the interrupt options")


class FeedbackRequest(BaseModel):
    """Only ids and the verdict: the question and answer are read from the server's own checkpoint."""

    thread_id: str = Field(max_length=100, pattern=r"^[\w.:-]+$")
    answer_id: str = Field(max_length=100, pattern=r"^[\w-]+$")
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=1000)


class Health(BaseModel):
    status: str = "ok"


@dataclass
class Backend:
    """What the API needs; tests pass fakes, production builds the real ones."""

    agent: Any  # a compiled graph with a checkpointer
    store: Any
    resolver: Callable[[str], Any]
    close: Callable[[], None] = lambda: None
    callbacks: Callable[[], list] = (
        list  # a fresh tracing handler per run; [] = no tracing
    )
    limiter: RateLimiter | None = None  # None: no limit (tests, local use)
    trust_proxy: bool = False
    save_feedback: Callable[[Feedback], None] | None = None  # None: /feedback is off
    feedback_limiter: RateLimiter | None = None  # apart: rating uses no question quota
    release: str | None = None


def sse(event: str, data: dict) -> str:
    return (
        f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
    )


def word_groups(text: str, size: int = TOKEN_WORDS) -> Iterator[str]:
    words = re.findall(r"\S+\s*", text)
    for i in range(0, len(words), size):
        yield "".join(words[i : i + size])


def trace_id_of(config: dict) -> str | None:
    """The Langfuse trace of this run, or None when tracing is off."""
    for handler in config.get("callbacks", []):
        if trace_id := getattr(handler, "last_trace_id", None):
            return trace_id
    return None


# Which Langfuse trace produced each answer. Kept on the server: a trace id sent by the browser
# would let anyone score another trace. The thread id goes in the key because Store namespace labels
# cannot contain ".", which a thread id may.
TRACES = ("answer_trace",)


def remember_trace(backend: Backend, thread: str, answer_id: str, config: dict) -> None:
    """Never raises: losing the link costs only the Langfuse score, not the answer."""
    if trace_id := trace_id_of(config):
        try:
            backend.store.put(TRACES, f"{thread}/{answer_id}", {"trace_id": trace_id})
        except Exception:
            log.warning("could not store the trace id", exc_info=True)


def trace_of(backend: Backend, thread: str, answer_id: str) -> str | None:
    item = backend.store.get(TRACES, f"{thread}/{answer_id}")
    return item.value["trace_id"] if item else None


def stream_run(backend: Backend, graph_input: Any, config: dict) -> Iterator[str]:
    """Run the graph and yield SSE strings as each node finishes."""
    thread = config["configurable"]["thread_id"]
    yield sse("start", {"thread_id": thread})
    try:
        for update in backend.agent.stream(graph_input, config, stream_mode="updates"):
            for node, payload in update.items():
                if node == "__interrupt__":
                    yield sse(
                        "interrupt", {"thread_id": thread, "payload": payload[0].value}
                    )
                    yield sse("done", {"paused": True})
                    return
                yield sse("step", {"node": node})
                if isinstance(payload, dict) and payload.get("evidence"):
                    yield sse(
                        "evidence",
                        {
                            "passages": [
                                {"n": e["n"], "label": e["label"], "link": e["link"]}
                                for e in payload["evidence"]
                            ]
                        },
                    )
        snapshot = backend.agent.get_state(config)
        values = snapshot.values
        record_scores(config.get("callbacks", []), values)
        answer_id = snapshot.config["configurable"]["checkpoint_id"]
        remember_trace(backend, thread, answer_id, config)
        for piece in word_groups(values["answer"]):
            yield sse("token", {"text": piece})
        yield sse(
            "answer",
            {
                "answer": values["answer"],
                "status": values["status"],
                "citations": values.get("citations", []),
                "sources": values.get("sources", []),
                "answer_id": answer_id,
            },
        )
    except (
        LLMUnavailable,
        BudgetExceeded,
    ) as error:  # a known outage: a user message, not a stack trace
        text = UNAVAILABLE if isinstance(error, LLMUnavailable) else BUDGET_MESSAGE
        yield sse("error", {"type": type(error).__name__, "message": text})
    except (
        Exception
    ) as error:  # the stream must end with an event, not a broken connection
        # the detail goes to the log only: it can name hosts, tables or keys
        log.exception("run failed, thread %s", thread)
        yield sse("error", {"type": type(error).__name__, "message": GENERIC_ERROR})
    yield sse("done", {"paused": False})


log = logging.getLogger("dupla_entrada.api")
STATIC = Path(__file__).parent / "static"


def log_request(event: str, **fields: Any) -> None:
    """One JSON line per request. The question text is NOT logged (it may be personal): only its
    length, the thread, the outcome and the time."""
    log.info(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str))


def rate_limited(
    backend: Backend, request: Request, limiter: RateLimiter | None
) -> JSONResponse | None:
    if limiter is None:
        return None
    key = client_key(
        dict(request.headers),
        request.client.host if request.client else None,
        backend.trust_proxy,
    )
    wait = limiter.check(key)
    if wait is None:
        return None
    log_request("rate_limited", client=key, retry_after=round(wait))
    return JSONResponse(
        {
            "detail": "Muitas perguntas em pouco tempo. Aguarde um pouco e tente de novo."
        },
        status_code=429,
        headers={"Retry-After": str(max(1, round(wait)))},
    )


HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}  # tell proxies not to buffer


def create_app(make_backend: Callable[[], Backend]) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.backend = make_backend()
        yield
        app.state.backend.close()

    app = FastAPI(title="Dupla Entrada", lifespan=lifespan)

    @app.get("/health", response_model=Health)
    def health() -> Health:
        return Health()

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.post("/ask", response_model=None)
    def ask(request: AskRequest, http: Request) -> StreamingResponse | JSONResponse:
        backend: Backend = app.state.backend
        if blocked := rate_limited(backend, http, backend.limiter):
            return blocked
        thread = request.thread_id or uuid.uuid4().hex
        started = time.perf_counter()

        def events() -> Iterator[str]:
            reply = handle_watchlist(
                request.question, request.user_id, backend.store, backend.resolver
            )
            if reply is not None:  # a memory command: no graph, no LLM
                yield sse("start", {"thread_id": thread})
                yield sse(
                    "answer",
                    {
                        "answer": reply,
                        "status": "answered",
                        "citations": [],
                        "sources": [],
                    },
                )
                yield sse("done", {"paused": False})
                return
            last = ""
            for chunk in stream_run(
                backend,
                {"question": request.question},
                run_config(thread, request.user_id, backend.callbacks()),
            ):
                if chunk.startswith(
                    ("event: answer", "event: error", "event: interrupt")
                ):
                    last = chunk.split("\n", 1)[0].removeprefix("event: ")
                yield chunk
            log_request(
                "ask",
                thread_id=thread,
                question_chars=len(request.question),
                outcome=last,
                seconds=round(time.perf_counter() - started, 2),
            )

        return StreamingResponse(
            events(), media_type="text/event-stream", headers=HEADERS
        )

    @app.post("/resume", response_model=None)
    def resume(
        request: ResumeRequest, http: Request
    ) -> StreamingResponse | JSONResponse:
        backend: Backend = app.state.backend
        if blocked := rate_limited(backend, http, backend.limiter):
            return blocked
        config = run_config(request.thread_id, request.user_id, backend.callbacks())
        if not backend.agent.get_state(config).next:
            raise HTTPException(
                status_code=409, detail="this conversation has no pending question"
            )
        return StreamingResponse(
            stream_run(backend, Command(resume=request.choice), config),
            media_type="text/event-stream",
            headers=HEADERS,
        )

    @app.post("/feedback", status_code=204, response_model=None)
    def feedback(request: FeedbackRequest, http: Request) -> Response:
        backend: Backend = app.state.backend
        if backend.save_feedback is None:
            raise HTTPException(status_code=503, detail="feedback is not enabled")
        if blocked := rate_limited(backend, http, backend.feedback_limiter):
            return blocked
        snapshot = backend.agent.get_state(
            {
                "configurable": {
                    "thread_id": request.thread_id,
                    "checkpoint_id": request.answer_id,
                }
            }
        )
        if snapshot.next or not snapshot.values.get("answer"):
            raise HTTPException(status_code=404, detail="no such answer")
        row = build_feedback(
            snapshot.values,
            request.thread_id,
            request.answer_id,
            request.rating,
            request.comment,
            trace_of(backend, request.thread_id, request.answer_id),
            backend.release,
        )
        backend.save_feedback(row)
        if row.trace_id:
            record_user_feedback(
                backend.callbacks(), row.trace_id, row.rating, row.comment
            )
        log_request("feedback", thread_id=row.thread_id, rating=row.rating)
        return Response(status_code=204)

    return app


def production_backend() -> Backend:
    """Real dependencies: Postgres persistence, the configured LLM, Voyage."""
    from contextlib import ExitStack

    import psycopg

    from dupla_entrada import feedback
    from dupla_entrada.config import settings
    from dupla_entrada.freshness import freshness_line
    from dupla_entrada.graph.agent import build_agent
    from dupla_entrada.graph.gate import make_gate
    from dupla_entrada.graph.persist import persistence
    from dupla_entrada.graph.resolve import db_resolver
    from dupla_entrada.observability import flush_tracing, tracing_callbacks
    from dupla_entrada.rag.embed import VOYAGE_4, Embedder
    from dupla_entrada.rag.generate import make_llm
    from dupla_entrada.rag.rerank import Reranker

    key = lambda k: k.get_secret_value() if k else None
    stack = ExitStack()
    saver, store = stack.enter_context(persistence(settings.database_url))
    llm = ResilientLLM(
        make_llm(
            settings.generation_provider,
            settings.generation_model,
            key(settings.anthropic_api_key),
            key(settings.openai_api_key),
        ),
        budget=DailyBudget(settings.daily_token_cap),
    )
    agent = build_agent(
        llm,
        Embedder(VOYAGE_4),
        Reranker(),
        settings.tools_database_url,
        saver,
        store,
        source_line=freshness_line(settings.tools_database_url),
        gate=make_gate(
            key(settings.typesafe_api_key), key(settings.ai_gateway_api_key)
        ),
        gate_threshold=settings.jev_threshold,
    )

    def save_feedback(row: Feedback) -> None:
        # the owner's URL: the tools' role is read-only. A click is rare: one connection each.
        with psycopg.connect(settings.database_url) as conn:
            feedback.save(conn, row)

    def close() -> None:
        stack.close()
        flush_tracing()  # do not lose the last traces on shutdown

    return Backend(
        agent,
        store,
        db_resolver(settings.tools_database_url),
        close,
        limiter=RateLimiter(settings.rate_limit_per_minute),
        trust_proxy=settings.trust_proxy,
        callbacks=lambda: tracing_callbacks(settings),
        save_feedback=save_feedback,
        feedback_limiter=RateLimiter(settings.rate_limit_per_minute * 3),
        release=settings.release,
    )


def app_from_env() -> FastAPI:
    logging.basicConfig(
        level=logging.INFO, format="%(message)s"
    )  # one JSON object per line
    return create_app(production_backend)
