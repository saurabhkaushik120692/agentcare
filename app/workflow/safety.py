"""The emergency check: does a request mention something that can't wait? (ADR 0006)

This is a fixed list of phrases, not medical judgement. It only decides who should look
first: a match puts the request in front of a person and shows the patient the emergency
number. It warns too often on purpose, because a missed emergency is far worse than a
false alarm.

Limits: English only, and no list is complete, so the form shows the emergency number to
everyone. A clinician must review this list before real patients use the app.
"""

import re


def _near(first: str, second: str) -> str:
    """Both words in either order, with up to three words between them.

    _near("chest", "pain") finds "chest pain" and "pain in my chest".
    """
    gap = r"\w* (?:\w+ ){0,3}"  # \w* lets "pain" also match "pains" and "painful"
    return rf"(?:{first}){gap}(?:{second})|(?:{second}){gap}(?:{first})"


# Regular expressions, matched against the text after _simplify(): lower case, no
# punctuation, "can't" written as "cant". Each must start at the beginning of a word but
# may end inside one, so "seizure" also finds "seizures".
_PATTERNS = (
    # Heart and stroke
    _near("chest", "pain|hurt|tight|pressure"),
    "heart attack|cardiac arrest|stroke",
    _near("face", "droop|numb"),
    _near("speech", "slur"),
    # Breathing
    r"(?:cant|cannot|can not|couldnt|unable to|hard to|trouble|difficulty|struggling to)"
    r" (?:\w+ ){0,2}breath",
    "shortness of breath|short of breath|not breathing|stopped breathing",
    _near("throat|tongue", "swell|swollen|closing"),
    "anaphyla",
    # Consciousness
    "unconscious|unresponsive|passed out|fainted|fainting|collapsed|seizure|convulsion",
    # Bleeding
    _near("bleeding", "heav|sever|wont stop|cant stop|a lot"),
    "(?:coughing|coughed|vomiting|vomited|throwing|threw) (?:up )?blood",
    # Poisoning
    "overdos|poisoned",
    r"(?:swallowed|drank) (?:\w+ ){0,3}(?:poison|bleach|acid|detergent)",
    # Self-harm. Not "hurt myself" alone: people write that about a sports injury.
    "suicid|self harm|kill myself|killing myself|harm myself|harming myself|cutting myself",
    "want to hurt myself|want to die|dont want to live|end my life|ending my life",
    # The patient says so
    "an emergency|medical emergency",
)
# One pattern out of all of them. \b is the start of a word.
_EMERGENCY = re.compile(r"\b(?:" + "|".join(_PATTERNS) + ")")


def _simplify(text: str) -> str:
    """Remove the differences that don't matter: "Can't  BREATHE!" becomes "cant breathe"."""
    # \u2019 is the curly apostrophe that phones type.
    text = re.sub("['\u2019`]", "", text.casefold())
    # Everything that is not a letter or digit becomes one space, line breaks included.
    return re.sub(r"[\W_]+", " ", text)


def sounds_like_emergency(text: str) -> bool:
    """True if the text contains one of the phrases, even in "no chest pain".

    It does not say which one. That would be health information, and it could end up in a
    log. Staff read the request itself anyway.
    """
    return _EMERGENCY.search(_simplify(text)) is not None
