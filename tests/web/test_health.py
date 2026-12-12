"""Tests for the /health and /ready endpoints."""

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app

pytestmark = pytest.mark.anyio


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_returns_503_when_database_is_unreachable() -> None:
    # Port 1 on this machine: nothing listens there, so the connection is refused.
    settings = Settings(db_host="127.0.0.1", db_port=1, db_password=SecretStr("unused"))
    app = create_app(settings)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "external_service_error"
    await app.state.engine.dispose()


async def test_ready_returns_ok_when_database_answers(db_client: AsyncClient) -> None:
    response = await db_client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
