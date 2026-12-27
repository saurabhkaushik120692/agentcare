"""Tests for the triage form."""

import pytest
from pydantic import ValidationError

from app.models import Intent
from app.schemas.request_queue import TriageForm
from app.web.forms import field_errors


def errors_for(intent: str, department_id: str) -> dict[str, str]:
    with pytest.raises(ValidationError) as caught:
        TriageForm.model_validate({"intent": intent, "department_id": department_id})
    return field_errors(caught.value)


def test_booking_needs_a_department() -> None:
    assert errors_for("book", "") == {"department_id": "Choose the department to book with."}


@pytest.mark.parametrize("intent", ["reschedule", "cancel", "documents"])
def test_for_the_others_it_is_optional(intent: str) -> None:
    form = TriageForm.model_validate({"intent": intent, "department_id": ""})
    assert form == TriageForm(intent=Intent(intent), department_id=None)


def test_a_missing_intent_is_the_only_error() -> None:
    assert errors_for("", "") == {"intent": "Choose what the patient needs."}


@pytest.mark.parametrize("department_id", ["0", "-1", "x", str(2**63)])
def test_wrong_values(department_id: str) -> None:
    assert errors_for("operate", department_id) == {
        "intent": "Check this value.",
        "department_id": "Check this value.",
    }
