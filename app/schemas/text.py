"""Tidying up text that someone typed. Shared by the forms."""

import unicodedata


def tidy_line(value: str, what: str) -> str:
    """Remove extra spaces and refuse characters that can't be shown.

    `what` starts the error message, such as "The name". An empty result is allowed: the
    caller decides whether the field may be left out.
    """
    # split() with no argument splits on any run of spaces, tabs or line breaks.
    line = " ".join(value.split())
    if not line.isprintable():
        raise ValueError(f"{what} contains characters that can't be used.")
    return line


def tidy_text(value: str, what: str) -> str:
    """The same for longer text, in which line breaks are kept."""
    # Browsers send a line break as two characters, but count it as one for maxlength.
    # Change them first, or someone at the limit would be told that their text is too long.
    text = value.replace("\r\n", "\n").strip()
    # Cc: control characters, such as NUL, which Postgres can't store. Not isprintable(),
    # which also refuses line breaks and the invisible joiners that Hindi text needs.
    if any(unicodedata.category(char) == "Cc" and char not in "\n\t" for char in text):
        raise ValueError(f"{what} contains characters that can't be used.")
    return text
