"""The pages for a forgotten password. Used without being signed in."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import InvalidLink, WeakPassword
from app.core.security import new_token
from app.schemas.registration import EmailForm
from app.services.accounts import PASSWORD_MIN_LENGTH
from app.services.password_reset import PasswordResetService
from app.web.deps import AppSettings, get_password_reset_service
from app.web.forms import FORM_EXPIRED, SECRET_PAGE_HEADERS, FormCsrf, field_errors
from app.web.templating import templates

router = APIRouter(tags=["password reset"])

PasswordReset = Annotated[PasswordResetService, Depends(get_password_reset_service)]

FORGOT_CSRF = FormCsrf(cookie="agentcare_forgot_csrf", path="/forgot-password")


def render_forgot(
    request: Request,
    settings: Settings,
    *,
    email: str = "",
    errors: dict[str, str] | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    csrf = new_token()
    response = templates.TemplateResponse(
        request,
        "password_reset/forgot.html",
        {
            "csrf_token": csrf,
            "values": {"email": email},
            "errors": errors or {},
            "error": error,
            "current": None,
        },
        status_code=status_code,
    )
    FORGOT_CSRF.set_cookie(response, csrf, settings)
    return response


# Unlike /login and /register, this does not send signed-in users to the home page: it is
# also how they can change their password for now.
@router.get("/forgot-password")
async def forgot_page(request: Request, settings: AppSettings) -> Response:
    return render_forgot(request, settings)


@router.post("/forgot-password")
async def forgot(
    request: Request,
    settings: AppSettings,
    password_reset: PasswordReset,
    email: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
) -> Response:
    if not FORGOT_CSRF.matches(request, csrf_token):
        return render_forgot(request, settings, email=email, error=FORM_EXPIRED, status_code=400)
    try:
        form = EmailForm(email=email)
    except ValidationError as exc:
        return render_forgot(
            request, settings, email=email, errors=field_errors(exc), status_code=400
        )

    await password_reset.request_reset(form.email)
    # The same page for everyone, whether or not the email has an account.
    response = RedirectResponse("/forgot-password/check-email", status_code=303)
    FORGOT_CSRF.delete_cookie(response)
    return response


@router.get("/forgot-password/check-email")
async def check_email_page(request: Request) -> Response:
    return templates.TemplateResponse(request, "password_reset/check_email.html", {"current": None})


def render_reset(request: Request, token: str, error: str | None = None) -> Response:
    return templates.TemplateResponse(
        request,
        "password_reset/reset.html",
        {"token": token, "min_length": PASSWORD_MIN_LENGTH, "error": error, "current": None},
        status_code=400 if error else 200,
        headers=SECRET_PAGE_HEADERS,
    )


def render_invalid_link(request: Request) -> Response:
    return templates.TemplateResponse(
        request,
        "password_reset/link_invalid.html",
        {"current": None},
        status_code=400,
        headers=SECRET_PAGE_HEADERS,
    )


@router.get("/reset-password")
async def reset_page(request: Request, password_reset: PasswordReset, token: str = "") -> Response:
    if not await password_reset.is_link_valid(token):
        return render_invalid_link(request)
    return render_reset(request, token)


# No CSRF token, for the same reason as POST /activate: the secret in the link is the
# permission, and nothing here depends on a cookie.
@router.post("/reset-password")
async def reset(
    request: Request,
    password_reset: PasswordReset,
    token: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_again: Annotated[str, Form()] = "",
) -> Response:
    if password != password_again:
        return render_reset(request, token, error="The two passwords are not the same.")
    try:
        await password_reset.reset(token, password)
    except WeakPassword as exc:
        return render_reset(request, token, error=exc.message)
    except InvalidLink:
        return render_invalid_link(request)
    return RedirectResponse("/login?password_saved=1", status_code=303, headers=SECRET_PAGE_HEADERS)
