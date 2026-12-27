"""Tests for the care request form."""

import pytest
from pydantic import ValidationError

from app.models.care_request import DESCRIPTION_MAX_LENGTH
from app.schemas.care_request import CareRequestForm


def test_keeps_the_patients_line_breaks() -> None:
    form = CareRequestForm(description="  My knee hurts.\r\n\r\nCan I come on Friday?\n ")

    assert form.description == "My knee hurts.\n\nCan I come on Friday?"


def test_accepts_other_scripts_and_emoji() -> None:
    # The first contains an invisible "zero width joiner", which is normal in Hindi.
    for text in ("मुझे डॉक्\u200dटर से मिलना है", "My knee hurts a lot 🤕"):
        assert CareRequestForm(description=text).description == text


def test_a_line_break_counts_as_one_character() -> None:
    # Exactly at the limit in the browser, although it sends 2 characters per line break.
    lines = "\r\n".join(["x" * 9] * (DESCRIPTION_MAX_LENGTH // 10)) + "x"

    assert len(CareRequestForm(description=lines).description) == DESCRIPTION_MAX_LENGTH


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   \n ",
        "help me",
        " " * 20 + "help",
        "x" * (DESCRIPTION_MAX_LENGTH + 1),
        "My knee\0hurts",
    ],
)
def test_refuses(text: str) -> None:
    with pytest.raises(ValidationError):
        CareRequestForm(description=text)
