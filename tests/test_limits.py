"""Abuse limits, the one-page UI and request logging (card F4-03)."""

import json
import logging

import httpx
import pytest
from test_api import make_backend, parse

from dupla_entrada.api.limits import DailyBudget, RateLimiter, client_key
from dupla_entrada.api.main import create_app
from dupla_entrada.graph.resilient import BudgetExceeded


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_the_limiter_allows_up_to_the_limit_then_says_how_long_to_wait():
    clock = Clock()
    limiter = RateLimiter(3, 60, clock)
    assert [limiter.check("a") for _ in range(3)] == [None, None, None]
    clock.now = 20
    assert limiter.check("a") == pytest.approx(
        40
    )  # the oldest hit leaves the window at t=60


def test_the_window_slides_and_clients_are_independent():
    clock = Clock()
    limiter = RateLimiter(1, 60, clock)
    assert limiter.check("a") is None and limiter.check("b") is None
    assert limiter.check("a") is not None
    clock.now = 61
    assert limiter.check("a") is None


def test_a_rejected_request_is_not_counted():
    clock = Clock()
    limiter = RateLimiter(1, 60, clock)
    limiter.check("a")
    for _ in range(5):
        limiter.check("a")  # rejected: must not extend the wait
    clock.now = 60
    assert limiter.check("a") is None


def test_the_forwarded_header_is_ignored_unless_a_proxy_is_trusted():
    headers = {"x-forwarded-for": "6.6.6.6, 9.9.9.9"}
    assert (
        client_key(headers, "10.0.0.1", trust_proxy=False) == "10.0.0.1"
    )  # cannot be spoofed
    assert (
        client_key(headers, "10.0.0.1", trust_proxy=True) == "9.9.9.9"
    )  # the hop our proxy appended
    assert client_key({}, None, trust_proxy=False) == "unknown"


def test_the_daily_budget_resets_on_a_new_day():
    day = ["2026-12-20"]
    budget = DailyBudget(100, today=lambda: day[0])
    budget.add(100)
    with pytest.raises(BudgetExceeded):
        budget.check()
    day[0] = "2026-12-21"
    budget.check()  # new day: allowed again
    assert budget.spent == 0


async def test_the_api_answers_429_with_retry_after_when_the_limit_is_hit():
    backend = make_backend()
    backend.limiter = RateLimiter(2, 60)
    app = create_app(lambda: backend)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c,
    ):
        for _ in range(2):
            assert (
                await c.post("/ask", json={"question": "o que anunciou?"})
            ).status_code == 200
        blocked = await c.post("/ask", json={"question": "o que anunciou?"})
        assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
        assert "Muitas perguntas" in blocked.json()["detail"]
        assert (await c.get("/health")).status_code == 200  # health is never limited


async def test_the_page_is_served_with_the_cvm_attribution_and_the_disclaimer():
    app = create_app(lambda: make_backend())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c,
    ):
        page = await c.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith(
        "text/html"
    )
    assert (
        "Fonte:" in page.text
        and "CVM, Portal Dados Abertos" in page.text
        and "ODbL" in page.text
    )
    assert "recomendação de investimento" in page.text
    assert "innerHTML" not in page.text  # answers are inserted as text, never as markup


async def test_the_request_log_has_the_outcome_but_not_the_question(caplog):
    app = create_app(lambda: make_backend())
    secret = "pergunta com dado pessoal 123.456.789-00"
    with caplog.at_level(logging.INFO, logger="dupla_entrada.api"):
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://t"
            ) as c,
        ):
            events = parse((await c.post("/ask", json={"question": secret})).text)
    record = json.loads(
        next(r.message for r in caplog.records if '"event": "ask"' in r.message)
    )
    assert (
        record["outcome"] == "answer"
        and record["question_chars"] == len(secret)
        and record["seconds"] >= 0
    )
    assert secret not in caplog.text and "123.456" not in caplog.text
    assert events[-1][0] == "done"
