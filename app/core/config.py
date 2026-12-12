"""Application settings, read from environment variables and the .env file."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["dev", "test", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogFormat = Literal["text", "json"]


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
