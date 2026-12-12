"""Tests for RequestIdMiddleware: the X-Request-ID header and the access log line."""

import logging
import re
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.logging_config import request_id_var
from app.main import create_app

pytestmark = pytest.mark.anyio


@pytest.fixture
async def app_client() -> AsyncIterator[AsyncClient]:
    """A client for an app with one extra test route that reports the current ID."""
    app: FastAPI = create_app()

    @app.get("/test/request-id")
    async def current_request_id() -> dict[str, str]:
        return {"request_id": request_id_var.get()}

    @app.get("/test/crash")
    async def crash() -> None:
        raise RuntimeError("boom")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_creates_an_id_when_none_is_sent(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_reuses_a_valid_incoming_id(client: AsyncClient) -> None:
    nginx_id = "0123456789abcdef0123456789abcdef"

    response = await client.get("/health", headers={"X-Request-ID": nginx_id})

    assert response.headers["X-Request-ID"] == nginx_id


@pytest.mark.parametrize("bad_id", ["short", "has spaces in it", "x" * 65, "semi;colon-1234"])
async def test_replaces_an_invalid_incoming_id(client: AsyncClient, bad_id: str) -> None:
    response = await client.get("/health", headers={"X-Request-ID": bad_id})

    assert response.headers["X-Request-ID"] != bad_id
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_route_sees_the_same_id_as_the_response_header(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/request-id")

    assert response.json()["request_id"] == response.headers["X-Request-ID"]


async def test_id_is_cleared_after_the_request(client: AsyncClient) -> None:
    await client.get("/health")

    assert request_id_var.get() == "-"


async def test_writes_one_access_line_per_request(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.access")

    await client.get("/health?token=secret")

    [record] = [r for r in caplog.records if r.name == "app.access"]
    assert record.getMessage() == "request finished"
    assert getattr(record, "method") == "GET"  # noqa: B009
    assert getattr(record, "path") == "/health"  # noqa: B009
    assert getattr(record, "status") == 200  # noqa: B009
    assert getattr(record, "duration_ms") >= 0  # noqa: B009


async def test_logs_status_500_when_the_route_raises(
    app_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.access")

    response = await app_client.get("/test/crash")

    assert response.status_code == 500
    [record] = [r for r in caplog.records if r.name == "app.access"]
    assert getattr(record, "status") == 500  # noqa: B009
