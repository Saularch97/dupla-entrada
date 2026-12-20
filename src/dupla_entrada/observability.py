"""Optional tracing with Langfuse (card F3-15).

Tracing is **off** unless both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are in `.env`, so the
app never needs Langfuse to run and tests never reach the network. When on, the LangChain callback
handler records every graph node and LLM call of a run as one trace, grouped by thread (session).

Privacy: a trace holds the prompts, which contain the user's question and the retrieved passages.
Do not point it at a shared Langfuse you do not control.
"""

from dupla_entrada.config import Config


def tracing_callbacks(config: Config) -> list:
    public, secret = config.langfuse_public_key, config.langfuse_secret_key
    # docker compose passes unset variables as empty strings: empty means off, like unset
    if not (
        public and public.get_secret_value() and secret and secret.get_secret_value()
    ):
        return []
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    Langfuse(  # registers the client the handler picks up
        public_key=config.langfuse_public_key.get_secret_value(),
        secret_key=config.langfuse_secret_key.get_secret_value(),
        host=config.langfuse_host,
    )
    return [CallbackHandler()]
