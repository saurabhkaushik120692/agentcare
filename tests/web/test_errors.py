"""Tests for the central error handlers and the 500 path in RequestIdMiddleware."""

import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.errors import (
    AppError,
    Conflict,
    ExternalServiceError,
    InvalidCredentials,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
)
from app.core.logging_config import RequestIdFilter
from app.main import create_app

pytestmark = pytest.mark.anyio


class SlotInPast(Conflict):
    """A subclass we never listed in STATUS_BY_ERROR."""

    code = "slot_in_past"


@pytest.fixture
async def app_client() -> AsyncIterator[AsyncClient]:
    """A client for an app with test routes that raise each kind of error."""
    app: FastAPI = create_app()

    @app.get("/test/raise/{name}")
    async def raise_error(name: str) -> None:
        errors: dict[str, AppError] = {
            "not-authenticated": NotAuthenticated(),
            "invalid-credentials": InvalidCredentials(),
            "not-found": NotFound("Appointment not found."),
            "permission-denied": PermissionDenied(),
            "conflict": Conflict(),
            "external": ExternalServiceError(),
            "plain": AppError(),
            "subclass": SlotInPast(),
        }
        raise errors[name]

    @app.get("/test/crash")
    async def crash() -> None:
        raise RuntimeError("password=hunter2 in a stack trace")

    @app.get("/test/needs-int")
    async def needs_int(count: int) -> dict[str, int]:
        return {"count": count}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.mark.parametrize(
    ("name", "status", "code"),
    [
        ("not-authenticated", 401, "not_authenticated"),
        ("invalid-credentials", 401, "invalid_credentials"),
        ("not-found", 404, "not_found"),
        ("permission-denied", 403, "permission_denied"),
        ("conflict", 409, "conflict"),
        ("external", 503, "external_service_error"),
        ("plain", 400, "app_error"),
        ("subclass", 409, "slot_in_past"),  # inherits Conflict's status
    ],
)
async def test_maps_domain_errors_to_status_and_code(
    app_client: AsyncClient, name: str, status: int, code: str
) -> None:
    response = await app_client.get(f"/test/raise/{name}")

    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_body_has_message_and_the_request_id(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/raise/not-found")

    error = response.json()["error"]
    assert error["message"] == "Appointment not found."
    assert error["request_id"] == response.headers["X-Request-ID"]


async def test_unknown_url_gets_our_404(client: AsyncClient) -> None:
    response = await client.get("/no/such/page")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_wrong_method_gets_405_with_allow_header(client: AsyncClient) -> None:
    response = await client.post("/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert response.headers["Allow"] == "GET"


async def test_validation_error_lists_fields_without_their_values(
    app_client: AsyncClient,
) -> None:
    response = await app_client.get("/test/needs-int?count=secret-value")

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["loc"] == ["query", "count"]
    assert "secret-value" not in response.text


async def test_crash_returns_500_without_internal_details(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/crash")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert "hunter2" not in response.text


async def test_crash_is_logged_with_traceback_and_request_id(
    app_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, logger="app.errors")
    # caplog has its own handler; give it the same filter our stdout handler has.
    caplog.handler.addFilter(RequestIdFilter())

    response = await app_client.get("/test/crash")

    [record] = [r for r in caplog.records if r.name == "app.errors"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None  # the traceback is in the log...
    assert getattr(record, "request_id") == response.headers["X-Request-ID"]  # noqa: B009


async def test_domain_error_is_logged_as_warning_without_traceback(
    app_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="app.errors")

    await app_client.get("/test/raise/conflict")

    [record] = [r for r in caplog.records if r.name == "app.errors"]
    assert record.levelno == logging.WARNING
    assert record.exc_info is None


# --- HTML error pages for browsers -------------------------------------------------

BROWSER_ACCEPT = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


async def test_browser_gets_an_html_page_with_message_and_reference(
    app_client: AsyncClient,
) -> None:
    response = await app_client.get("/test/raise/not-found", headers=BROWSER_ACCEPT)

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Not Found" in response.text
    assert "Appointment not found." in response.text
    assert response.headers["X-Request-ID"] in response.text


async def test_browser_gets_the_html_404_page_for_an_unknown_url(client: AsyncClient) -> None:
    response = await client.get("/no/such/page", headers=BROWSER_ACCEPT)

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")


async def test_browser_500_page_shows_reference_but_no_internal_details(
    app_client: AsyncClient,
) -> None:
    response = await app_client.get("/test/crash", headers=BROWSER_ACCEPT)

    assert response.status_code == 500
    assert "Internal Server Error" in response.text
    assert response.headers["X-Request-ID"] in response.text
    assert "hunter2" not in response.text


async def test_error_responses_vary_by_accept_header(client: AsyncClient) -> None:
    response = await client.get("/no/such/page")

    assert response.headers["Vary"] == "Accept"
