"""What someone types to register a patient, checked and tidied up."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

import phonenumbers
from email_validator import EmailNotValidError, validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationInfo

NAME_MAX_LENGTH = 200
EARLIEST_BIRTH_DATE = date(1900, 1, 1)  # the same limit as the database's CHECK


def _tidy_name(value: str) -> str:
    # split() with no argument splits on any run of spaces, tabs or line breaks.
    name = " ".join(value.split())
    if not name:
        raise ValueError("Enter the patient's full name.")
    if not name.isprintable():
        raise ValueError("The name contains characters that can't be used.")
    return name


def _tidy_email(value: str) -> str:
    try:
        # Checks the spelling only. check_deliverability would ask DNS about the domain:
        # slow, and a DNS problem would stop people from signing up. The activation link
        # is the real proof that the address works.
        # allow_smtputf8=False refuses letters like "é" before the @, which many mail
        # servers can't handle.
        result = validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError:
        raise ValueError("Enter an email address like name@example.com.") from None
    # The ASCII form of the whole address: "ana@bücher.de" is "ana@xn--bcher-kva.de" to
    # mail servers. Always set when allow_smtputf8 is False.
    assert result.ascii_email is not None
    return result.ascii_email


def _tidy_phone(value: str, info: ValidationInfo) -> str:
    """Turn any usual way of writing a number into one form: "+919876543210".

    With one form in the database, staff find "98765 43210" however it was typed.
    """
    # `context` is what the caller passed to model_validate(..., context={...}).
    context: dict[str, Any] = info.context or {}
    try:
        number = phonenumbers.parse(value, context.get("phone_region"))
    except phonenumbers.NumberParseException:
        number = None
    if number is None or not phonenumbers.is_valid_number(number):
        raise ValueError("Enter a valid phone number, with the country code if it is not local.")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def _check_birth_date(value: date) -> date:
    # The server's clock is in UTC, and the day starts up to 14 hours earlier further
    # east. Allowing one day more means a baby born today can be registered in India.
    if value > datetime.now(UTC).date() + timedelta(days=1):
        raise ValueError("The date of birth can't be in the future.")
    if value < EARLIEST_BIRTH_DATE:
        raise ValueError("Check the year of the date of birth.")
    return value


# An email address, checked and tidied. A name for the long form, so that every form
# with an email field applies exactly the same rules.
EmailAddress = Annotated[str, Field(max_length=254), AfterValidator(_tidy_email)]


class PatientDetails(BaseModel):
    """The registration form, the same for self sign-up and for a walk-in.

    Build it with the country that phone numbers without a country code belong to:

        PatientDetails.model_validate(form, context={"phone_region": "IN"})

    A wrong value raises pydantic's ValidationError, which lists every wrong field at
    once, so the form can show all the messages together.
    """

    model_config = ConfigDict(frozen=True)

    # AfterValidator(f): once the value has the right type, pass it through f. What f
    # returns is stored, and a ValueError it raises becomes that field's message.
    full_name: Annotated[str, Field(max_length=NAME_MAX_LENGTH), AfterValidator(_tidy_name)]
    email: EmailAddress
    phone: Annotated[str, Field(max_length=40), AfterValidator(_tidy_phone)]
    date_of_birth: Annotated[date, AfterValidator(_check_birth_date)]


class EmailForm(BaseModel):
    """A form that asks only for an email: correcting one, or asking for a password reset."""

    model_config = ConfigDict(frozen=True)

    email: EmailAddress
