"""A wrapper that keeps provider failures from reaching the user as stack traces (card F3-12).

`ResilientLLM(primary, fallback=None, ...)` has the same `parse` / `answer` / `invoke` surface as
the adapters. Per call it applies, in this order:

1. **token budget**: refuse before calling when the budget is spent (`BudgetExceeded`);
2. **circuit breaker**: after `breaker_threshold` consecutive failed calls the primary is skipped
   for `breaker_cooldown` seconds, so a provider outage costs one fast failure, not 3 retries
   with sleeps on every question;
3. **retry** the primary on transient errors (timeout, 429, 5xx, connection) with exponential
   backoff and full jitter, at most `retries` extra attempts;
4. **fallback** model once the primary is out of attempts or the breaker is open;
5. otherwise `LLMUnavailable`, which the entry point turns into a short user message.

Not retried: `LLMOutputError` (the model answered, badly: retrying the same prompt rarely helps;
the graph has its own bounded verify loop), validation errors, and 4xx other than 408/409/429
(a wrong key or a bad request will not fix itself).

Time and sleep are injected so tests run instantly. The per-call timeout is enforced by running the
call in a worker thread: when it fires, the thread is abandoned (it ends when the SDK call does),
which is acceptable for a short-lived API process; the SDK's own `timeout=` is the real cut.
"""

import contextvars
import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from pydantic import BaseModel

UNAVAILABLE = "O serviço de linguagem está indisponível no momento. Tente novamente em alguns minutos."
BUDGET_MESSAGE = "O limite de uso de hoje foi atingido. Tente novamente mais tarde."


class LLMUnavailable(Exception):
    """Every attempt, including the fallback, failed with a transient error."""


class BudgetExceeded(Exception):
    """The token budget is spent."""


def is_transient(error: BaseException) -> bool:
    """Timeouts, connection errors, 408/409/429 and 5xx. Provider SDKs expose `status_code`."""
    if isinstance(error, TimeoutError | ConnectionError | FutureTimeout):
        return True
    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status in (408, 409, 429) or status >= 500
    return type(error).__name__ in {
        "APITimeoutError",
        "APIConnectionError",
        "RateLimitError",
        "InternalServerError",
        "OverloadedError",
    }


class TokenBudget:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.spent = 0

    def check(self) -> None:
        if self.spent >= self.limit:
            raise BudgetExceeded(f"{self.spent} of {self.limit} tokens used")

    def add(self, tokens: int) -> None:
        self.spent += tokens


class CircuitBreaker:
    def __init__(
        self, threshold: int, cooldown: float, clock: Callable[[], float]
    ) -> None:
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def open(self) -> bool:
        if self.opened_at is None:
            return False
        return (
            self.clock() - self.opened_at < self.cooldown
        )  # after the cooldown, one trial call

    def success(self) -> None:
        self.failures, self.opened_at = 0, None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = self.clock()


def tokens_of(llm: Any) -> int:
    return getattr(llm, "input_tokens", 0) + getattr(llm, "output_tokens", 0)


class ResilientLLM:
    def __init__(
        self,
        primary: Any,
        fallback: Any | None = None,
        *,
        retries: int = 2,
        base_delay: float = 0.5,
        max_delay: float = 8.0,
        timeout: float | None = 30.0,
        breaker_threshold: int = 3,
        breaker_cooldown: float = 30.0,
        budget: TokenBudget | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.primary, self.fallback = primary, fallback
        self.retries, self.base_delay, self.max_delay, self.timeout = (
            retries,
            base_delay,
            max_delay,
            timeout,
        )
        self.breaker = CircuitBreaker(breaker_threshold, breaker_cooldown, clock)
        self.budget = budget
        self.sleep, self.jitter = sleep, jitter
        self.attempts = 0  # provider calls made, retries included
        self.used_fallback = 0

    @property
    def model(self) -> str:
        return self.primary.model

    def _call(self, llm: Any, method: str, args: tuple) -> Any:
        self.attempts += 1
        before = tokens_of(llm)
        try:
            if self.timeout is None:
                return getattr(llm, method)(*args)
            with ThreadPoolExecutor(max_workers=1) as pool:
                # a new thread starts with an empty context: without the copy the trace is
                # lost and each LLM call shows up in Langfuse as a trace of its own
                context = contextvars.copy_context()
                future = pool.submit(context.run, getattr(llm, method), *args)
                try:
                    return future.result(timeout=self.timeout)
                except FutureTimeout:
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise TimeoutError(f"no answer within {self.timeout}s") from None
        finally:
            if self.budget is not None:
                self.budget.add(tokens_of(llm) - before)

    def _run(self, method: str, *args: Any) -> Any:
        if self.budget is not None:
            self.budget.check()
        last: BaseException | None = None
        if not self.breaker.open:
            for attempt in range(self.retries + 1):
                try:
                    result = self._call(self.primary, method, args)
                except Exception as error:
                    if not is_transient(error):
                        raise
                    last = error
                    self.breaker.failure()
                    if self.breaker.open or attempt == self.retries:
                        break
                    self.sleep(
                        self.jitter(
                            0, min(self.max_delay, self.base_delay * 2**attempt)
                        )
                    )
                else:
                    self.breaker.success()
                    return result
        if self.fallback is not None:
            self.used_fallback += 1
            try:
                return self._call(self.fallback, method, args)
            except Exception as error:
                if not is_transient(error):
                    raise
                last = error
        raise LLMUnavailable(
            f"provider unavailable: {last!r}" if last else "circuit open"
        ) from last

    def parse(self, system: str, user: str, schema: type[BaseModel]) -> Any:
        return self._run("parse", system, user, schema)

    def answer(self, system: str, user: str) -> Any:
        return self._run("answer", system, user)

    def invoke(self, prompt: str) -> str:
        return self._run("invoke", prompt)


def safe_invoke(
    agent: Any, graph_input: Any, config: dict, source_line: str = "Fonte: CVM"
) -> dict:
    """`agent.invoke` that turns provider outages and a spent budget into a user message.

    The result has the same keys the API reads (`status`, `answer`, `citations`, `sources`) and never
    contains a number: the failure happens before any answer exists."""
    try:
        agent.invoke(graph_input, config)
        return dict(agent.get_state(config).values)
    except BudgetExceeded:
        message, status = BUDGET_MESSAGE, "budget"
    except LLMUnavailable:
        message, status = UNAVAILABLE, "unavailable"
    return {
        "status": status,
        "answer": f"{message}\n\n{source_line}",
        "citations": [],
        "sources": [],
    }
