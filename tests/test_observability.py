"""Tracing is optional and never touches the network without keys (card F3-15)."""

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
    assert traced["metadata"] == {"langfuse_session_id": "t", "langfuse_user_id": "u"}


def test_empty_keys_from_compose_do_not_turn_tracing_on():
    config = Config(
        database_url="postgresql://x",
        langfuse_public_key="",
        langfuse_secret_key="",
        _env_file=None,
    )
    assert tracing_callbacks(config) == []
