"""Patient sign-up and account activation: the pages used before signing in."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import InvalidLink, WeakPassword
from app.core.security import new_token
from app.schemas.registration import PatientDetails
from app.services.accounts import PASSWORD_MIN_LENGTH
from app.services.registration import RegistrationService
from app.web.deps import AppSettings, MaybeSession, get_registration_service
from app.web.forms import FORM_EXPIRED, FormCsrf, field_errors
from app.web.templating import templates

router = APIRouter(tags=["registration"])

Registration = Annotated[RegistrationService, Depends(get_registration_service)]

REGISTER_CSRF = FormCsrf(cookie="agentcare_register_csrf", path="/register")

# The activation page's address contains the secret token.
SECRET_PAGE_HEADERS = {
    # Don't tell other sites (Bootstrap's CDN, say) the address this page came from.
    "Referrer-Policy": "no-referrer",
    # Don't keep a copy of the page in the browser's or a proxy's cache.
    "Cache-Control": "no-store",
}


def render_register(
    request: Request,
    settings: Settings,
    *,
    values: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    """Render the sign-up form. After a mistake, with what was typed and what is wrong."""
    csrf = new_token()
    response = templates.TemplateResponse(
        request,
        "registration/register.html",
        {
            "csrf_token": csrf,
            "values": values or {},
            "errors": errors or {},
            "error": error,
            "current": None,
        },
        status_code=status_code,
    )
    REGISTER_CSRF.set_cookie(response, csrf, settings)
    return response


@router.get("/register")
async def register_page(request: Request, settings: AppSettings, current: MaybeSession) -> Response:
    if current is not None:
        return RedirectResponse("/", status_code=303)
    return render_register(request, settings)


@router.post("/register")
async def register(
    request: Request,
    settings: AppSettings,
    registration: Registration,
    # All optional here, so that an empty field gets our message next to it instead of
    # FastAPI's general error page. PatientDetails does the real checks.
    full_name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    date_of_birth: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
) -> Response:
    values = {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "date_of_birth": date_of_birth,
    }
    if not REGISTER_CSRF.matches(request, csrf_token):
        return render_register(
            request, settings, values=values, error=FORM_EXPIRED, status_code=400
        )
    try:
        details = PatientDetails.model_validate(
            values, context={"phone_region": settings.default_phone_region}
        )
    except ValidationError as exc:
        return render_register(
            request, settings, values=values, errors=field_errors(exc), status_code=400
        )

    await registration.sign_up(details)
    # The same page for everyone, whether or not the email already had an account.
    response = RedirectResponse("/register/check-email", status_code=303)
    REGISTER_CSRF.delete_cookie(response)
    return response


@router.get("/register/check-email")
async def check_email_page(request: Request) -> Response:
    return templates.TemplateResponse(request, "registration/check_email.html", {"current": None})


def render_activate(request: Request, token: str, error: str | None = None) -> Response:
    return templates.TemplateResponse(
        request,
        "registration/activate.html",
        {"token": token, "min_length": PASSWORD_MIN_LENGTH, "error": error, "current": None},
        status_code=400 if error else 200,
        headers=SECRET_PAGE_HEADERS,
    )


def render_invalid_link(request: Request) -> Response:
    return templates.TemplateResponse(
        request,
        "registration/link_invalid.html",
        {"current": None},
        status_code=400,
        headers=SECRET_PAGE_HEADERS,
    )


@router.get("/activate")
async def activate_page(request: Request, registration: Registration, token: str = "") -> Response:
    if not await registration.is_activation_link_valid(token):
        return render_invalid_link(request)
    return render_activate(request, token)


# No CSRF token here. It protects against another site using what the browser is allowed
# to do, but this form uses nothing from the browser: no session, no cookie. The secret
# token in the link is the permission, and another site does not have it.
@router.post("/activate")
async def activate(
    request: Request,
    registration: Registration,
    token: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_again: Annotated[str, Form()] = "",
) -> Response:
    if password != password_again:
        return render_activate(request, token, error="The two passwords are not the same.")
    try:
        await registration.activate(token, password)
    except WeakPassword as exc:
        return render_activate(request, token, error=exc.message)
    except InvalidLink:
        return render_invalid_link(request)
    return RedirectResponse("/login?activated=1", status_code=303, headers=SECRET_PAGE_HEADERS)
