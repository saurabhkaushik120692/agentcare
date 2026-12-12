"""Tests for the log formatters, the request ID filter and configure_logging()."""

import json
import logging
import sys
from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.logging_config import (
    TEXT_FORMAT,
    JsonFormatter,
    RequestIdFilter,
    TextFormatter,
    configure_logging,
    request_id_var,
)


def make_record(
    msg: str = "appointment booked", *, exc: bool = False, **extra: object
) -> logging.LogRecord:
    """Build a LogRecord the way logger.info(msg, extra=...) would, with request_id set."""
    exc_info = None
    if exc:
        try:
            raise ValueError("boom")
        except ValueError:
            exc_info = sys.exc_info()
    record = logging.getLogger("app.services.booking").makeRecord(
        "app.services.booking", logging.INFO, __file__, 1, msg, (), exc_info, extra=extra
    )
    RequestIdFilter().filter(record)
    return record


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Put the root logger back as it was, since configure_logging changes it globally."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_filter_uses_dash_outside_a_request() -> None:
    record = make_record()

    assert getattr(record, "request_id") == "-"  # noqa: B009


def test_filter_copies_current_request_id() -> None:
    token = request_id_var.set("3f2a9c4e")
    try:
        record = make_record()
    finally:
        request_id_var.reset(token)

    assert getattr(record, "request_id") == "3f2a9c4e"  # noqa: B009


def test_json_formatter_writes_fields_and_extras() -> None:
    line = JsonFormatter().format(make_record(appointment_id=42))

    entry = json.loads(line)
    assert entry["level"] == "INFO"
    assert entry["logger"] == "app.services.booking"
    assert entry["msg"] == "appointment booked"
    assert entry["request_id"] == "-"
    assert entry["appointment_id"] == 42
    assert entry["ts"].endswith("+00:00")


def test_json_formatter_keeps_traceback_in_one_line() -> None:
    line = JsonFormatter().format(make_record(exc=True))

    assert "\n" not in line
    assert "ValueError: boom" in json.loads(line)["exc"]


def test_text_formatter_is_readable_and_shows_extras() -> None:
    line = TextFormatter(TEXT_FORMAT).format(make_record(appointment_id=42))

    assert "INFO" in line
    assert "app.services.booking [req=-] appointment booked appointment_id=42" in line


@pytest.mark.usefixtures("restore_logging")
def test_configure_logging_writes_json_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    settings = Settings(log_format="json", log_level="INFO", db_password=SecretStr("unused"))
    configure_logging(settings)

    logging.getLogger("app.test").info("hello", extra={"patient_id": 7})
    logging.getLogger("app.test").debug("hidden below INFO")

    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["patient_id"] == 7
