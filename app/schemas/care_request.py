"""What a patient writes to ask for care."""

import unicodedata
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

from app.models.care_request import DESCRIPTION_MAX_LENGTH

DESCRIPTION_MIN_LENGTH = 10


def _tidy_description(value: str) -> str:
    # Browsers send a line break as two characters, but count it as one for maxlength.
    # Change them first, or someone at the limit would be told that their text is too long.
    text = value.replace("\r\n", "\n").strip()
    # Cc: control characters, such as NUL, which Postgres can't store. Not isprintable(),
    # which also refuses line breaks and the invisible joiners that Hindi text needs.
    if any(unicodedata.category(char) == "Cc" and char not in "\n\t" for char in text):
        raise ValueError("The text contains characters that can't be used.")
    if len(text) < DESCRIPTION_MIN_LENGTH:
        raise ValueError("Tell us a little more, so that we can help you.")
    if len(text) > DESCRIPTION_MAX_LENGTH:
        raise ValueError(f"Use at most {DESCRIPTION_MAX_LENGTH} characters.")
    return text


class CareRequestForm(BaseModel):
    model_config = ConfigDict(frozen=True)

    # The lengths are checked in the validator, after tidying, so there is no Field() here.
    description: Annotated[str, AfterValidator(_tidy_description)]
