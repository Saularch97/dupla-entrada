from pathlib import Path

import pytest
from pydantic import ValidationError


@pytest.fixture
def config_cls(monkeypatch: pytest.MonkeyPatch):
    """Import Config lazily: the module builds `settings` at import time."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://import:import@localhost/import")
    from dupla_entrada.config import Config

    monkeypatch.delenv("DATABASE_URL")
    return Config


def test_reads_database_url_from_environment(
    config_cls, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db:5432/test")

    settings = config_cls(_env_file=None)

    assert settings.database_url == "postgresql://u:p@db:5432/test"


def test_reads_database_url_from_env_file(
    config_cls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://file:file@localhost/file\n")

    settings = config_cls(_env_file=env_file)

    assert settings.database_url == "postgresql://file:file@localhost/file"


def test_environment_wins_over_env_file(
    config_cls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://file:file@localhost/file\n")
    monkeypatch.setenv("DATABASE_URL", "postgresql://env:env@localhost/env")

    settings = config_cls(_env_file=env_file)

    assert settings.database_url == "postgresql://env:env@localhost/env"


def test_missing_database_url_fails_loudly(
    config_cls, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        config_cls(_env_file=None)

    assert exc_info.value.errors()[0]["loc"] == ("database_url",)


def test_ignores_unrelated_keys_in_env_file(
    config_cls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """docker compose reads POSTGRES_* from the same .env; Config must not choke."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "POSTGRES_USER=dupla\nDATABASE_URL=postgresql://file:file@localhost/file\n"
    )

    settings = config_cls(_env_file=env_file)

    assert settings.database_url == "postgresql://file:file@localhost/file"
