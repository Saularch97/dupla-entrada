"""A scripted LLM for offline tests (cards F3-01 onwards).

`FakeLLM([...])` answers calls in order. A reply is a string (`invoke`), a Pydantic object or a dict
(`parse`, `answer`), or an Exception instance (raised: simulates provider failures, E11). It records
every prompt and raises when the script runs out: a test that calls the model more often than it
declared fails instead of silently getting a default.
"""

from typing import Any

from pydantic import BaseModel

from dupla_entrada.rag.generate import Answer


class FakeLLM:
    model = "fake"

    def __init__(self, replies: list[Any]) -> None:
        self._replies = list(replies)
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.input_tokens = 0
        self.output_tokens = 0

    def _next(self, prompt: str, system: str = "") -> Any:
        self.prompts.append(prompt)
        self.systems.append(system)
        if not self._replies:
            raise AssertionError(
                f"FakeLLM script exhausted; unexpected call: {prompt[:80]!r}"
            )
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        self.input_tokens += len(prompt.split())
        self.output_tokens += 10
        return reply

    def invoke(self, prompt: str) -> str:
        return str(self._next(prompt))

    def parse(self, system: str, user: str, schema: type[BaseModel]) -> Any:
        reply = self._next(user, system)
        if isinstance(reply, schema):
            return reply
        if isinstance(reply, dict):
            return schema.model_validate(reply)
        raise AssertionError(f"scripted reply {reply!r} does not fit {schema.__name__}")

    def answer(self, system: str, user: str) -> Answer:
        return self.parse(system, user, Answer)

    @property
    def calls(self) -> int:
        return len(self.prompts)

    @property
    def unused(self) -> int:
        return len(self._replies)
