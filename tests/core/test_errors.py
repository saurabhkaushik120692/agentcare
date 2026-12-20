"""Tests for the domain exception classes."""

import pytest

from app.core.errors import (
    AppError,
    Conflict,
    ExternalServiceError,
    InvalidCredentials,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
)

ALL_ERRORS: list[type[AppError]] = [
    NotAuthenticated,
    InvalidCredentials,
    NotFound,
    PermissionDenied,
    Conflict,
    ExternalServiceError,
]


@pytest.mark.parametrize("error_class", ALL_ERRORS)
def test_every_error_is_an_app_error(error_class: type[AppError]) -> None:
    # One `except AppError` (or one handler) must catch all of them.
    with pytest.raises(AppError):
        raise error_class()


@pytest.mark.parametrize("error_class", ALL_ERRORS)
def test_uses_the_default_message_when_none_is_given(error_class: type[AppError]) -> None:
    error = error_class()

    assert error.message == error_class.default_message
    assert str(error) == error_class.default_message


def test_a_specific_message_replaces_the_default() -> None:
    error = NotFound("Appointment not found.")

    assert error.message == "Appointment not found."
    assert str(error) == "Appointment not found."


def test_every_error_has_its_own_code() -> None:
    codes = [error_class.code for error_class in [AppError, *ALL_ERRORS]]

    assert len(codes) == len(set(codes))


def test_keeps_the_original_exception_as_its_cause() -> None:
    original = TimeoutError("smtp.example.com:587 timed out")

    with pytest.raises(ExternalServiceError) as caught:
        try:
            raise original
        except TimeoutError as exc:
            raise ExternalServiceError() from exc

    # The internal detail stays on __cause__ (for the log), not in the user message.
    assert caught.value.__cause__ is original
    assert "smtp" not in caught.value.message
