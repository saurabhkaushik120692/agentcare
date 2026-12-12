"""Turn exceptions into HTTP error responses, all in one place.

Routes and services never build error responses themselves. They raise, and the
handlers here decide the status code and the body. For now every body is JSON:
    {"error": {"code": "not_found", "message": "...", "request_id": "..."}}
Step 3 adds an HTML page for browsers.
"""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.errors import AppError, Conflict, ExternalServiceError, NotFound, PermissionDenied
from app.core.logging_config import request_id_var

logger = logging.getLogger("app.errors")

# Which HTTP status each domain error becomes. The domain classes know nothing
# about HTTP; only this table does. Subclasses we add later inherit their parent's
# status (see status_for).
STATUS_BY_ERROR: dict[type[AppError], int] = {
    NotFound: 404,
    PermissionDenied: 403,
    Conflict: 409,
    ExternalServiceError: 503,
}

INTERNAL_ERROR_MESSAGE = "Something went wrong on our side. Please try again later."


def status_for(error: AppError) -> int:
    """Return the status for this error's class, or for its closest listed parent."""
    for cls in type(error).__mro__:
        if cls in STATUS_BY_ERROR:
            return STATUS_BY_ERROR[cls]
    return 400  # a plain AppError: something about the request was not acceptable


def error_response(
    status: int,
    code: str,
    message: str,
    *,
    details: list[dict[str, Any]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """Build the one error body shape every client sees."""
    body: dict[str, Any] = {
        "code": code,
        "message": message,
        # Shown to the user as a reference, so support can find the matching log lines.
        "request_id": request_id_var.get(),
    }
    if details is not None:
        body["details"] = details
    return JSONResponse({"error": body}, status_code=status, headers=headers)


# Starlette types every handler as (Request, Exception), so the handlers below take
# `Exception` and narrow it with isinstance. A narrower parameter type would fail
# Pyright strict, because Starlette may (by its types) pass any exception.


async def handle_app_error(request: Request, exc: Exception) -> Response:
    """Expected errors raised by our own code: NotFound, Conflict and so on."""
    assert isinstance(exc, AppError)
    status = status_for(exc)
    # Expected, so no traceback. Log the cause's type only: its text may hold
    # personal data, and the code that chained it can log details itself.
    cause = type(exc.__cause__).__name__ if exc.__cause__ else None
    logger.warning(
        "request failed: %s",
        exc.code,
        extra={"error_code": exc.code, "status": status, "cause": cause},
    )
    return error_response(status, exc.code, exc.message)


async def handle_http_exception(request: Request, exc: Exception) -> Response:
    """Errors from routing itself: unknown URL (404), wrong method (405)."""
    assert isinstance(exc, StarletteHTTPException)
    if exc.status_code == 404:
        return error_response(404, NotFound.code, NotFound.default_message)
    phrase = HTTPStatus(exc.status_code).phrase  # e.g. "Method Not Allowed"
    code = phrase.lower().replace(" ", "_")  # e.g. "method_not_allowed"
    # Keep Starlette's headers: a 405 must say which methods are allowed.
    return error_response(exc.status_code, code, phrase + ".", headers=exc.headers)


async def handle_validation_error(request: Request, exc: Exception) -> Response:
    """The request did not match the route's declared types (query, path, JSON body)."""
    assert isinstance(exc, RequestValidationError)
    # Only where and what. FastAPI's raw errors also echo the submitted value,
    # which could be a password or a phone number.
    details = [{"loc": list(err["loc"]), "msg": err["msg"]} for err in exc.errors()]
    return error_response(
        422, "validation_error", "Some fields are missing or invalid.", details=details
    )


def unhandled_error_response(exc: Exception) -> Response:
    """A bug or outage we did not expect. Called by RequestIdMiddleware.

    It runs inside that middleware (not as a FastAPI handler) so the request ID is
    still set: the traceback log line and the response both carry it.
    """
    # logger.exception logs at ERROR and adds the full traceback.
    logger.exception("unhandled error: %s", type(exc).__name__)
    # Never the exception text: it can hold SQL, file paths or personal data.
    return error_response(500, "internal_error", INTERNAL_ERROR_MESSAGE)


def register_error_handlers(app: FastAPI) -> None:
    """Attach the handlers above to the app. Called once by create_app."""
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
