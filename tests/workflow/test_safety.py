"""Tests for the emergency phrase check. Pure text in, True or False out."""

import pytest

from app.workflow.safety import sounds_like_emergency


@pytest.mark.parametrize(
    "text",
    [
        "I have chest pain since this morning",
        "There is a strong pain in my chest",
        "My chest feels very tight",
        "I can't breathe properly",
        "I can\u2019t breathe",  # the curly apostrophe that phones type
        "i cannot really breathe",
        "He is having trouble breathing",
        "Shortness of breath when lying down",
        "My father is unconscious",
        "She fainted twice",
        "I think it is a HEART   ATTACK",
        "heart\nattack",
        "half of his face is drooping",
        "Her speech is slurred",
        "He had a seizure",
        "The bleeding won't stop",
        "bleeding heavily after the operation",
        "I am coughing up blood",
        "My tongue is swelling",
        "took an overdose",
        "she drank some bleach",
        "I want to kill myself",
        "I'm feeling suicidal",
        "I don't want to live any more",
        "i want to end my life",
        "This is an emergency!",
    ],
)
def test_emergencies(text: str) -> None:
    assert sounds_like_emergency(text)


@pytest.mark.parametrize(
    "text",
    [
        "I would like a cardiology appointment next week, attaching my ECG.",
        "Please move my appointment to Friday",
        "Knee pain after running. I had a chest X-ray last year.",
        "I hurt myself playing football and my ankle is swollen",
        "Skin rash on both arms",
        "I need to renew the report for my heart check-up",
        "My blood test results are missing",
        "",
    ],
)
def test_ordinary_requests(text: str) -> None:
    assert not sounds_like_emergency(text)


@pytest.mark.parametrize("text", ["No chest pain", "It is not an emergency"])
def test_it_warns_too_often_on_purpose(text: str) -> None:
    # Understanding "no" would take more than a list of phrases, and getting it wrong once
    # could miss a real emergency. A person reads the request and sees that it is fine.
    assert sounds_like_emergency(text)
