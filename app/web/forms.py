"""Helpers shared by the pages that show a form."""

from dataclasses import dataclass

from fastapi import Request, Response
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import tokens_match

FORM_EXPIRED = "Your form has expired. Please try again."

# For the pages opened from an emailed link, whose address contains the secret token.
SECRET_PAGE_HEADERS = {
    # Don't tell other sites (Bootstrap's CDN, say) the address this page came from.
    "Referrer-Policy": "no-referrer",
    # Don't keep a copy of the page in the browser's or a proxy's cache.
    "Cache-Control": "no-store",
}


@dataclass(frozen=True, slots=True)
class FormCsrf:
    """CSRF protection for a form that is used before signing in.

    Signed-in forms compare with a token stored in the session (verify_csrf in deps.py).
    Here there is no session yet, so the page puts one random value both in a cookie and
    in the form, and the POST checks that they match (a "double-submit cookie"). Another
    site can make the browser submit our form, but it can neither read nor set our
    cookie, so it cannot make them match.
    """

    cookie: str
    path: str  # the browser sends the cookie to this page only
    max_age: int = 60 * 60  # an hour to fill in the form

    def set_cookie(self, response: Response, token: str, settings: Settings) -> None:
        response.set_cookie(
            self.cookie,
            token,
            max_age=self.max_age,
            path=self.path,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
        )

    def matches(self, request: Request, form_token: str) -> bool:
        cookie_token = request.cookies.get(self.cookie, "")
        return bool(cookie_token) and tokens_match(form_token, cookie_token)

    def delete_cookie(self, response: Response) -> None:
        response.delete_cookie(self.cookie, path=self.path)


def field_errors(exc: ValidationError) -> dict[str, str]:
    """One message per wrong field, for showing next to it: {"phone": "Enter a valid..."}."""
    messages: dict[str, str] = {}
    for error in exc.errors():
        field = str(error["loc"][0])
        details = error.get("ctx", {})
        if error["type"] == "value_error":
            # Raised by our own check. error["msg"] would add "Value error, " in front.
            message = str(details["error"])
        elif error["type"].startswith("date"):
            message = "Enter a complete date."
        elif error["type"].startswith("time"):
            message = "Enter a time."
        elif error["type"] == "string_too_long":
            message = f"Use at most {details['max_length']} characters."
        else:
            message = "Check this value."
        messages.setdefault(field, message)
    return messages
