"""Is Langfuse reachable and are the keys accepted? No LLM, no tokens.

    uv run python scripts/check_langfuse.py

Sends one tiny test trace named "check_langfuse" and flushes it, so you can find it in the UI.
"""

import sys

from dupla_entrada.config import settings
from dupla_entrada.observability import check_tracing, flush_tracing, tracing_enabled


def main() -> int:
    if not tracing_enabled(settings):
        print(
            "OFF: LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY must both be set in .env"
        )
        return 1
    if not check_tracing(settings):
        print(f"FAILED: {settings.langfuse_host} did not accept the keys")
        return 1
    from langfuse import get_client

    with get_client().start_as_current_observation(
        name="check_langfuse", as_type="span", input="ping", output="pong"
    ):
        pass
    flush_tracing()
    print(
        f"OK: keys accepted by {settings.langfuse_host}; look for the trace 'check_langfuse'"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
