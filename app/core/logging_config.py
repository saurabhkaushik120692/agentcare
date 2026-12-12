"""Logging setup: where log lines go and what they look like.

The rest of the code only does `logger = logging.getLogger(__name__)` and calls
`logger.info(...)`. Everything about format and destination is decided here, once.
"""

import json
import logging
import logging.config
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings

# The current request's ID. Middleware sets it per request (step 3); "-" outside one.
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

# Attribute names every LogRecord has. Any other attribute came from `extra=`.
_BLANK_RECORD = logging.LogRecord("", 0, "", 0, "", None, None)
# color_message is a duplicate of the message with terminal colours, added by uvicorn.
_STANDARD_RECORD_ATTRS = frozenset(vars(_BLANK_RECORD)) | {
    "message",
    "asctime",
    "request_id",
    "color_message",
}

TEXT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s [req=%(request_id)s] %(message)s"


def _extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    """Return the fields the caller passed with `extra=`."""
    return {k: v for k, v in vars(record).items() if k not in _STANDARD_RECORD_ATTRS}


class RequestIdFilter(logging.Filter):
    """Copy the current request ID onto every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        setattr(record, "request_id", request_id_var.get())  # noqa: B010
        return True  # never drop a record, only add to it


class TextFormatter(logging.Formatter):
    """Human-readable lines for the terminal, with extra fields as key=value."""

    def formatMessage(self, record: logging.LogRecord) -> str:  # noqa: N802
        line = super().formatMessage(record)
        extras = _extra_fields(record)
        if extras:
            line += " " + " ".join(f"{key}={value}" for key, value in extras.items())
        return line


class JsonFormatter(logging.Formatter):
    """One JSON object per line, for log tools to search by field."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC)
        entry: dict[str, Any] = {
            "ts": ts.isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "msg": record.getMessage(),
            **_extra_fields(record),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        # default=str turns values JSON can't handle (dates, Decimals) into text.
        return json.dumps(entry, default=str, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    """Send all logs, including uvicorn's, to stdout in the configured format."""
    logging.config.dictConfig(
        {
            "version": 1,
            # Keep loggers that libraries already created; just reroute them.
            "disable_existing_loggers": False,
            "filters": {"request_id": {"()": RequestIdFilter}},
            "formatters": {
                "text": {"()": TextFormatter, "fmt": TEXT_FORMAT, "datefmt": "%H:%M:%S"},
                "json": {"()": JsonFormatter},
            },
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": settings.log_format,
                    "filters": ["request_id"],
                },
            },
            "root": {"level": settings.log_level, "handlers": ["stdout"]},
            # Uvicorn attaches its own handlers. Remove them and let its records
            # flow up to the root logger, so they get our format too.
            "loggers": {
                "uvicorn": {"handlers": [], "propagate": True},
                # Our middleware writes the access line instead (with request ID and
                # duration), so uvicorn's own access line is silenced. It only logs
                # at INFO, so a WARNING threshold hides it.
                "uvicorn.access": {"handlers": [], "propagate": True, "level": "WARNING"},
            },
        }
    )
