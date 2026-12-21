"""Optional tracing with Langfuse (card F3-15).

Tracing is **off** unless both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are in `.env`, so the
app never needs Langfuse to run and tests never reach the network. When on, the LangChain callback
handler records every graph node and LLM call of a run as one trace, grouped by thread (session).

How it is wired (Langfuse SDK 5.x, checked against the installed package):
  * ONE shared Langfuse client per process (batches and sends in a background thread);
  * a NEW `CallbackHandler` per run (it carries that run's trace context), made by `tracing_callbacks`;
  * `run_config` adds the session id, the user id, tags and a run name through the run metadata;
  * short-lived processes (the CLI, the API on shutdown) call `flush_tracing()`, or the last traces are lost.

Privacy: a trace holds the prompts, which contain the user's question and the retrieved passages.
Langfuse Cloud receives those traces (US or EU region, set by the base URL): say so to the users of a public
demo, or leave the keys out of the deployment.
"""

from dupla_entrada.config import Config

_client_started = False


def tracing_enabled(config: Config) -> bool:
    """docker compose passes unset variables as empty strings: empty means off, like unset."""
    public, secret = config.langfuse_public_key, config.langfuse_secret_key
    return bool(
        public and public.get_secret_value() and secret and secret.get_secret_value()
    )


def _start_client(config: Config) -> None:
    global _client_started
    if _client_started:
        return
    from langfuse import Langfuse

    assert config.langfuse_public_key and config.langfuse_secret_key
    Langfuse(  # registers the shared client the handlers pick up
        public_key=config.langfuse_public_key.get_secret_value(),
        secret_key=config.langfuse_secret_key.get_secret_value(),
        host=config.langfuse_host,
    )
    _client_started = True


def tracing_callbacks(config: Config) -> list:
    """[] when tracing is off, else one fresh handler: call it once per run, never share a handler."""
    if not tracing_enabled(config):
        return []
    from langfuse.langchain import CallbackHandler

    _start_client(config)
    return [CallbackHandler()]


def openai_client_class():
    """`openai.OpenAI`, or Langfuse's drop-in wrapper of it when tracing is on.

    The graph calls the OpenAI SDK directly (not a LangChain model), so the callback handler cannot see
    those calls. The wrapper records each one as a generation: prompt, answer, model, tokens and cost.
    """
    import openai

    from dupla_entrada.config import settings

    if not tracing_enabled(settings):
        return openai.OpenAI
    from langfuse.openai import OpenAI

    _start_client(settings)
    return OpenAI


def flush_tracing() -> None:
    """Send what is still buffered. Safe to call when tracing is off."""
    if _client_started:
        from langfuse import get_client

        get_client().flush()


def check_tracing(config: Config) -> bool:
    """True when the keys are accepted by the Langfuse server (used by scripts/check_langfuse.py)."""
    if not tracing_enabled(config):
        return False
    from langfuse import get_client

    _start_client(config)
    import httpx
    from langfuse.api.core.api_error import ApiError

    try:
        return bool(get_client().auth_check())
    except (
        ApiError,
        httpx.HTTPError,
    ):  # 401 (wrong keys or host), connection refused: just "no"
        return False
