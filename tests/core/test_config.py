"""Tests for the Settings class and get_settings()."""

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Give every test a clean start, unaffected by your own .env or environment.

    Settings looks for ".env" in the current folder, so we move into an empty
    temporary folder and remove any AGENTCARE_ variables from the environment.
    """
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("AGENTCARE_"):
            monkeypatch.delenv(name)


def test_defaults_when_nothing_is_set() -> None:
    settings = Settings()

    assert settings.app_env == "dev"
    assert settings.log_level == "INFO"
    assert settings.log_format == "text"


def test_reads_prefixed_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_LOG_LEVEL", "DEBUG")

    settings = Settings()

    assert settings.log_level == "DEBUG"


def test_ignores_variable_without_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = Settings()

    assert settings.log_level == "INFO"


def test_rejects_invalid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError):
        Settings()


def test_reads_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("AGENTCARE_LOG_FORMAT=json\n", encoding="utf-8")

    settings = Settings()

    assert settings.log_format == "json"


def test_environment_variable_wins_over_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("AGENTCARE_LOG_FORMAT=json\n", encoding="utf-8")
    monkeypatch.setenv("AGENTCARE_LOG_FORMAT", "text")

    settings = Settings()

    assert settings.log_format == "text"


def test_rejects_unknown_prefixed_variable_in_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("AGENTCARE_LOG_LEVLE=DEBUG\n", encoding="utf-8")

    with pytest.raises(ValidationError):
        Settings()


def test_get_settings_returns_the_same_object_every_time() -> None:
    get_settings.cache_clear()

    assert get_settings() is get_settings()
