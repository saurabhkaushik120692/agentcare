"""Tidying up a line of text that someone typed. Shared by the forms."""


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
