"""Tracing is optional and never touches the network without keys (card F3-15)."""

import pytest

from dupla_entrada import observability
from dupla_entrada.config import Config
from dupla_entrada.graph.agent import run_config
from dupla_entrada.observability import tracing_callbacks


def test_without_keys_there_are_no_callbacks():
    assert (
        tracing_callbacks(
            Config(
                database_url="postgresql://x",
                langfuse_public_key=None,
                langfuse_secret_key=None,
                _env_file=None,
            )
        )
        == []
    )


def test_one_key_alone_does_not_turn_tracing_on():
    assert (
        tracing_callbacks(
            Config(
                database_url="postgresql://x",
                langfuse_public_key="pk",
                langfuse_secret_key=None,
                _env_file=None,
            )
        )
        == []
    )


def test_run_config_adds_callbacks_and_the_session_only_when_given():
    plain = run_config("t", "u")
    assert "callbacks" not in plain and "metadata" not in plain
    traced = run_config("t", "u", callbacks=["handler"])
    assert traced["callbacks"] == ["handler"]
    assert traced["metadata"] == {
        "langfuse_session_id": "t",
        "langfuse_user_id": "u",
        "langfuse_tags": ["dupla-entrada"],
    }
    assert traced["run_name"] == "dupla-entrada"


def test_empty_keys_from_compose_do_not_turn_tracing_on():
    config = Config(
        database_url="postgresql://x",
        langfuse_public_key="",
        langfuse_secret_key="",
        _env_file=None,
    )
    assert tracing_callbacks(config) == []


def test_langfuse_host_accepts_both_names_the_langfuse_ui_uses(monkeypatch):
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://us.cloud.langfuse.com")
    assert (
        Config(database_url="postgresql://x", _env_file=None).langfuse_host
        == "https://us.cloud.langfuse.com"
    )
    monkeypatch.delenv("LANGFUSE_BASE_URL")
    monkeypatch.setenv("LANGFUSE_HOST", "http://other:3000")
    assert (
        Config(database_url="postgresql://x", _env_file=None).langfuse_host
        == "http://other:3000"
    )


def test_flush_and_check_are_harmless_without_keys():
    from dupla_entrada.observability import check_tracing, flush_tracing

    # explicit None: _env_file=None still reads keys exported in the shell
    off = Config(
        database_url="postgresql://x",
        langfuse_public_key=None,
        langfuse_secret_key=None,
        _env_file=None,
    )

    flush_tracing()  # no client was started: nothing to send, no error
    assert check_tracing(off) is False


async def test_the_api_gives_every_run_its_own_tracing_handlers():
    """/ask must pass backend.callbacks() to the graph, once per run (a handler is never shared)."""
    import httpx
    from langchain_core.callbacks import BaseCallbackHandler
    from test_api import make_backend

    from dupla_entrada.api.main import create_app

    class Recorder(BaseCallbackHandler):
        def __init__(self) -> None:
            self.chains: list[str] = []

        def on_chain_start(self, serialized, inputs, **kwargs):
            self.chains.append(kwargs.get("name") or "")

    made: list[Recorder] = []

    def callbacks() -> list:
        made.append(Recorder())
        return [made[-1]]

    backend = make_backend()
    backend.callbacks = callbacks
    app = create_app(lambda: backend)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as client,
    ):
        for _ in range(2):
            await client.post("/ask", json={"question": "lucro da Petrobras"})

    assert len(made) == 2 and made[0] is not made[1]
    assert all(r.chains for r in made)  # the graph really ran with that handler


@pytest.mark.parametrize(
    ("override", "commit", "expected"),
    [
        (None, None, None),
        (None, "abc123", "abc123"),
        ("v1", "abc123", "v1"),
        ("", "abc123", "abc123"),  # compose passes an unset variable as ""
        ("", "", None),
    ],
)
def test_the_release_is_the_override_or_the_deployed_commit(
    monkeypatch, override, commit, expected
):
    for name, value in (
        ("LANGFUSE_RELEASE", override),
        ("RAILWAY_GIT_COMMIT_SHA", commit),
    ):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    assert Config(database_url="x", _env_file=None).release == expected


def test_the_release_reaches_the_langfuse_client(monkeypatch):
    sent = {}
    monkeypatch.setattr("langfuse.Langfuse", lambda **kwargs: sent.update(kwargs))
    monkeypatch.setattr(observability, "_client_started", False)
    config = Config(
        database_url="x",
        langfuse_public_key="pk",
        langfuse_secret_key="sk",
        langfuse_release="abc123",
        _env_file=None,
    )
    observability._start_client(config)
    assert sent["release"] == "abc123"
