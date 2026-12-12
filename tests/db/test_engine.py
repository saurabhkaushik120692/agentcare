"""Tests for the connection URL, the engine and the session factory."""

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.db.engine import build_database_url, make_engine, make_session_factory


def make_settings(password: str = "secret") -> Settings:
    return Settings(
        db_host="db.example",
        db_port=6543,
        db_user="agentcare",
        db_password=SecretStr(password),
        db_name="agentcare_test",
    )


def test_url_is_built_from_the_settings() -> None:
    url = build_database_url(make_settings())

    assert url.drivername == "postgresql+asyncpg"
    assert url.host == "db.example"
    assert url.port == 6543
    assert url.username == "agentcare"
    assert url.password == "secret"
    assert url.database == "agentcare_test"


def test_special_characters_in_password_are_escaped() -> None:
    url = build_database_url(make_settings(password="p@ss/w:rd"))

    rendered = url.render_as_string(hide_password=False)

    assert "p%40ss%2Fw%3Ard@db.example" in rendered
    assert url.password == "p@ss/w:rd"


def test_url_hides_password_when_printed() -> None:
    url = build_database_url(make_settings())

    assert "secret" not in str(url)


@pytest.mark.anyio
async def test_engine_and_session_factory_are_configured() -> None:
    engine = make_engine(make_settings())
    try:
        factory = make_session_factory(engine)

        assert factory.kw["expire_on_commit"] is False
        assert engine.pool._pre_ping is True  # pyright: ignore[reportAttributeAccessIssue, reportPrivateUsage]
    finally:
        await engine.dispose()
