"""Tests for the Settings class and get_settings()."""

import os
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.core.config import get_settings, load_settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Give every test a clean start, unaffected by your own .env or environment.

    Settings looks for ".env" in the current folder, so we move into an empty
    temporary folder and remove any AGENTCARE_ variables from the environment.
    Then we set the one required value, so each test only sets what it checks.
    """
    monkeypatch.chdir(tmp_path)
    for name in list(os.environ):
        if name.upper().startswith("AGENTCARE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AGENTCARE_DB_PASSWORD", "test-password")


def test_defaults_when_nothing_is_set() -> None:
    settings = load_settings()

    assert settings.app_env == "dev"
    assert settings.log_level == "INFO"
    assert settings.log_format == "text"
    assert settings.db_host == "localhost"
    assert settings.db_port == 5432
    assert settings.db_user == "agentcare"
    assert settings.db_name == "agentcare"
    assert settings.session_cookie_name == "agentcare_session"
    assert settings.session_lifetime == timedelta(hours=12)
    assert settings.session_idle_timeout == timedelta(minutes=30)
    assert settings.cookie_secure is True
    assert settings.smtp_security == "starttls"
    assert settings.clinic_time_zone == ZoneInfo("Asia/Kolkata")


def test_reads_prefixed_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_LOG_LEVEL", "DEBUG")

    settings = load_settings()

    assert settings.log_level == "DEBUG"


def test_ignores_variable_without_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = load_settings()

    assert settings.log_level == "INFO"


def test_rejects_invalid_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_LOG_LEVEL", "LOUD")

    with pytest.raises(ValidationError):
        load_settings()


def test_reads_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("AGENTCARE_LOG_FORMAT=json\n", encoding="utf-8")

    settings = load_settings()

    assert settings.log_format == "json"


def test_environment_variable_wins_over_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env").write_text("AGENTCARE_LOG_FORMAT=json\n", encoding="utf-8")
    monkeypatch.setenv("AGENTCARE_LOG_FORMAT", "text")

    settings = load_settings()

    assert settings.log_format == "text"


def test_rejects_unknown_prefixed_variable_in_env_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("AGENTCARE_LOG_LEVLE=DEBUG\n", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_settings()


def test_get_settings_returns_the_same_object_every_time() -> None:
    get_settings.cache_clear()

    assert get_settings() is get_settings()


def test_db_password_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENTCARE_DB_PASSWORD")

    with pytest.raises(ValidationError):
        load_settings()


def test_db_password_is_hidden_when_printed() -> None:
    settings = load_settings()

    assert "test-password" not in repr(settings)
    assert settings.db_password.get_secret_value() == "test-password"


@pytest.mark.parametrize("port", ["0", "70000", "abc"])
def test_rejects_invalid_db_port(monkeypatch: pytest.MonkeyPatch, port: str) -> None:
    monkeypatch.setenv("AGENTCARE_DB_PORT", port)

    with pytest.raises(ValidationError):
        load_settings()


def test_reads_session_durations_as_hours_minutes_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AGENTCARE_SESSION_LIFETIME", "08:00:00")
    monkeypatch.setenv("AGENTCARE_SESSION_IDLE_TIMEOUT", "00:15:00")

    settings = load_settings()

    assert settings.session_lifetime == timedelta(hours=8)
    assert settings.session_idle_timeout == timedelta(minutes=15)


@pytest.mark.parametrize("name", ["AGENTCARE_SESSION_LIFETIME", "AGENTCARE_SESSION_IDLE_TIMEOUT"])
def test_rejects_a_zero_session_duration(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "00:00:00")

    with pytest.raises(ValidationError):
        load_settings()


def test_rejects_idle_timeout_not_shorter_than_lifetime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_SESSION_LIFETIME", "01:00:00")
    monkeypatch.setenv("AGENTCARE_SESSION_IDLE_TIMEOUT", "01:00:00")

    with pytest.raises(ValidationError, match="shorter than session_lifetime"):
        load_settings()


def test_secure_cookies_can_be_turned_off_for_local_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_COOKIE_SECURE", "false")

    assert load_settings().cookie_secure is False


def test_smtp_username_without_password_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_SMTP_USERNAME", "mailer")

    with pytest.raises(ValidationError, match="or neither"):
        load_settings()


def test_smtp_password_is_never_sent_unencrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_SMTP_USERNAME", "mailer")
    monkeypatch.setenv("AGENTCARE_SMTP_PASSWORD", "secret")
    monkeypatch.setenv("AGENTCARE_SMTP_SECURITY", "none")

    with pytest.raises(ValidationError, match="must be starttls or tls"):
        load_settings()


def test_public_base_url_must_be_a_web_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_PUBLIC_BASE_URL", "agentcare.example.com")

    with pytest.raises(ValidationError):
        load_settings()


def test_phone_region_must_be_a_two_letter_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTCARE_DEFAULT_PHONE_REGION", "+91")

    with pytest.raises(ValidationError):
        load_settings()


@pytest.mark.parametrize("number", ["", "call us", "112 or 108"])
def test_emergency_number_must_be_a_number(monkeypatch: pytest.MonkeyPatch, number: str) -> None:
    monkeypatch.setenv("AGENTCARE_EMERGENCY_NUMBER", number)

    with pytest.raises(ValidationError):
        load_settings()


@pytest.mark.parametrize("name", ["", "Kolkata", "+05:30"])
def test_clinic_time_zone_must_exist(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("AGENTCARE_CLINIC_TIME_ZONE", name)

    with pytest.raises(ValidationError):
        load_settings()
