"""Application settings, read from environment variables and the .env file."""

from datetime import timedelta
from functools import lru_cache
from typing import Literal, Self
from zoneinfo import ZoneInfo

from pydantic import Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["dev", "test", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogFormat = Literal["text", "json"]
SmtpSecurity = Literal["none", "starttls", "tls"]


class Settings(BaseSettings):
    """All configuration the app needs, checked once at startup.

    Each field is filled from the environment variable named AGENTCARE_ plus the
    field name in upper case, for example `log_level` from AGENTCARE_LOG_LEVEL.
    Real environment variables win over values in the .env file.
    """

    model_config = SettingsConfigDict(
        env_prefix="AGENTCARE_",
        env_file=".env",
        env_file_encoding="utf-8",
        # An AGENTCARE_ variable that matches no field (a typo) is an error.
        extra="forbid",
        # Settings never change while the app runs.
        frozen=True,
    )

    app_env: AppEnv = "dev"
    log_level: LogLevel = "INFO"
    log_format: LogFormat = "text"

    # PostgreSQL connection parts. app/db builds the connection URL from them.
    db_host: str = "localhost"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_user: str = "agentcare"
    # Required: no default, so a missing password stops the app at startup.
    # SecretStr prints as "**********" in logs and reprs.
    db_password: SecretStr
    db_name: str = "agentcare"

    # Login sessions (ADR 0004). Durations are written as HH:MM:SS in .env, e.g. 12:00:00.
    session_cookie_name: str = "agentcare_session"
    # Absolute limit: a session ends this long after login, however active it is.
    session_lifetime: timedelta = Field(default=timedelta(hours=12), gt=timedelta(0))
    # Idle limit: a session also ends after this long with no request.
    session_idle_timeout: timedelta = Field(default=timedelta(minutes=30), gt=timedelta(0))
    # Secure cookies are only sent over HTTPS. True unless turned off, so production is
    # safe even if the setting is forgotten. Set it to false for plain-HTTP local runs.
    cookie_secure: bool = True

    # Where people reach this site. Links in emails start with it. It is a setting, and
    # not taken from the request, because the Host header can be faked: an attacker could
    # make us email a link that leads to their site.
    public_base_url: HttpUrl = HttpUrl("http://localhost:8000")

    # The country of phone numbers typed without a country code, as a two-letter code.
    default_phone_region: str = Field(default="IN", pattern="^[A-Z]{2}$")

    # The number we tell patients to call in an emergency. 112 is India's.
    emergency_number: str = Field(default="112", pattern="^[0-9]{2,15}$")

    # Where the clinic is. Pages show times, and read them from forms, in this zone: an
    # appointment at 9:00 is at 9:00 there, wherever the person looking at it is.
    clinic_time_zone: ZoneInfo = ZoneInfo("Asia/Kolkata")

    # Outgoing email over SMTP (ADR 0009). The defaults reach a local Mailpit, except
    # that encryption is on unless turned off, for the same reason as cookie_secure.
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_security: SmtpSecurity = "starttls"
    # Mailpit needs no login; Amazon SES does.
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    # Who emails come from. Real sending needs a domain we own and have verified.
    email_from_name: str = "AgentCare"
    email_from_address: str = "no-reply@example.com"

    # Password given to every demo user the seed script creates (python -m app.seed).
    # Optional: only the seed script needs it, and the app runs without it.
    seed_password: SecretStr | None = None

    @model_validator(mode="after")
    def _idle_timeout_shorter_than_lifetime(self) -> Self:
        # mode="after": runs once every field is parsed, so it can compare two of them.
        if self.session_idle_timeout >= self.session_lifetime:
            raise ValueError("session_idle_timeout must be shorter than session_lifetime")
        return self

    @model_validator(mode="after")
    def _smtp_login_is_complete_and_encrypted(self) -> Self:
        if (self.smtp_username is None) != (self.smtp_password is None):
            raise ValueError("set both smtp_username and smtp_password, or neither")
        if self.smtp_password is not None and self.smtp_security == "none":
            raise ValueError("smtp_security must be starttls or tls when smtp_password is set")
        return self


def load_settings() -> Settings:
    """Read settings from the environment and the .env file.

    Pyright reads `Settings()` like a normal constructor call and reports the
    required `db_password` as a missing argument. It cannot know that pydantic-settings
    fills it from the environment, so the warning is silenced here, in one place.
    """
    return Settings()  # pyright: ignore[reportCallIssue]


@lru_cache
def get_settings() -> Settings:
    """Return the app's settings, reading the environment only on the first call."""
    return load_settings()
