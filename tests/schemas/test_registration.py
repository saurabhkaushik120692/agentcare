"""Tests for the registration form's checks."""

from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.schemas.registration import PatientDetails

VALID = {
    "full_name": "Ana Patient",
    "email": "ana@example.com",
    "phone": "98765 43210",
    "date_of_birth": "1990-01-31",
}


def details(**changes: str) -> PatientDetails:
    return PatientDetails.model_validate(VALID | changes, context={"phone_region": "IN"})


def test_valid_details_are_tidied() -> None:
    result = details(full_name="  Ana \t Patient ", email=" Ana@Example.COM ")

    assert result.full_name == "Ana Patient"
    # The part before the @ is kept as typed: strictly, only the mail server knows
    # whether case matters there. Our lookups ignore case.
    assert result.email == "Ana@example.com"
    assert result.date_of_birth == date(1990, 1, 31)


@pytest.mark.parametrize("typed", ["98765 43210", "+91-9876543210", "09876543210"])
def test_one_phone_number_has_one_form(typed: str) -> None:
    assert details(phone=typed).phone == "+919876543210"


def test_foreign_phone_number_with_its_country_code() -> None:
    assert details(phone="+1 (415) 555-0123").phone == "+14155550123"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("full_name", "   "),
        ("full_name", "Ana\x00Patient"),
        ("full_name", "a" * 201),
        ("email", "not an email"),
        ("email", "ana@example.com, eve@example.com"),
        ("email", "josé@example.com"),
        ("phone", "12345"),
        ("phone", "call me"),
        ("date_of_birth", "31/01/1990"),
        ("date_of_birth", "0198-05-01"),
        ("date_of_birth", (datetime.now(UTC) + timedelta(days=3)).date().isoformat()),
    ],
)
def test_rejects_a_wrong_value(field: str, value: str) -> None:
    with pytest.raises(ValidationError) as caught:
        details(**{field: value})

    assert [error["loc"] for error in caught.value.errors()] == [(field,)]


def test_reports_every_wrong_field_at_once() -> None:
    with pytest.raises(ValidationError) as caught:
        details(email="x", phone="y")

    assert {error["loc"][0] for error in caught.value.errors()} == {"email", "phone"}
