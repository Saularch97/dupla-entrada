"""Abuse limits for a public demo (card F4-03): a per-client rate limit and a daily token cap.

Both are **in memory and per process**: with several workers each counts alone, and a restart resets
them. That is enough for a single-container demo; a shared store (Redis, the database) would be
needed to scale out, and it is not built.
"""

import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime

from dupla_entrada.graph.resilient import TokenBudget


class RateLimiter:
    """Sliding window: at most `limit` requests per `window` seconds for each key."""

    def __init__(
        self,
        limit: int,
        window: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.limit, self.window, self.clock = limit, window, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> float | None:
        """None if the request is allowed (and counted); else seconds to wait before retrying."""
        now = self.clock()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return self.window - (now - hits[0])
        hits.append(now)
        if (
            len(self._hits) > 10_000
        ):  # forget clients that went quiet, so memory stays bounded
            for stale in [
                k for k, v in self._hits.items() if not v or now - v[-1] >= self.window
            ]:
                del self._hits[stale]
        return None


class DailyBudget(TokenBudget):
    """A `TokenBudget` that starts again at the first call of a new UTC day."""

    def __init__(self, limit: int, today: Callable[[], str] | None = None) -> None:
        super().__init__(limit)
        self.today = today or (lambda: datetime.now(UTC).date().isoformat())
        self.day = self.today()

    def _roll(self) -> None:
        if self.today() != self.day:
            self.day, self.spent = self.today(), 0

    def check(self) -> None:
        self._roll()
        super().check()

    def add(self, tokens: int) -> None:
        self._roll()
        super().add(tokens)


def client_key(headers: dict[str, str], peer: str | None, trust_proxy: bool) -> str:
    """The address to rate-limit. `X-Forwarded-For` is only believed when a proxy we run sets it:
    otherwise any client could pick a fresh value per request and never be limited."""
    if trust_proxy and (forwarded := headers.get("x-forwarded-for")):
        return forwarded.split(",")[
            -1
        ].strip()  # the last hop is the one our own proxy appended
    return peer or "unknown"
