"""HTTP middleware: give every request an ID and write one access log line for it."""

import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging_config import request_id_var

logger = logging.getLogger("app.access")

REQUEST_ID_HEADER = "X-Request-ID"

# What we accept from the X-Request-ID header: 8 to 64 letters, digits or dashes.
# nginx's $request_id (32 hex characters) and UUIDs both match. Anything else, such
# as a huge value or one with line breaks that could fake log lines, is replaced.
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


def request_id_from(request: Request) -> str:
    """Reuse a valid incoming X-Request-ID (set by nginx), or create a new one."""
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    if _VALID_REQUEST_ID.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Wrap every request: set its ID for logging, time it, and log the result."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request_id_from(request)
        # From here on, every log line in this request (any module) carries this ID.
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        status_code = 500  # what the client gets if the route raises an error
        try:
            response = await call_next(request)  # runs the route and inner middleware
            status_code = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        finally:
            # Runs on success and on error, so every request gets exactly one line.
            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            logger.info(
                "request finished",
                extra={
                    "method": request.method,
                    # Path only: the query string can hold tokens or personal data.
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": duration_ms,
                },
            )
            request_id_var.reset(token)
