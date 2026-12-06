"""Application settings, read from environment variables and the .env file."""

from functools import lru_cache
from typing import Literal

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


@lru_cache
def get_settings() -> Settings:
    """Return the app's settings, reading the environment only on the first call."""
    return Settings()
