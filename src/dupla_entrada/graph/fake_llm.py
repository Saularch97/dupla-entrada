"""A scripted LLM for offline tests (card F3-01).

`FakeLLM(["numeric", "textual"])` answers the first call with "numeric" and the second with
"textual". It records every prompt, and raises when the script runs out: a test that calls the
model more often than it declared fails instead of silently getting a default.
"""


class FakeLLM:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.prompts: list[str] = []

    def invoke(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self._replies:
            raise AssertionError(
                f"FakeLLM script exhausted; unexpected call: {prompt[:80]!r}"
            )
        return self._replies.pop(0)

    @property
    def calls(self) -> int:
        return len(self.prompts)

    @property
    def unused(self) -> int:
        return len(self._replies)
