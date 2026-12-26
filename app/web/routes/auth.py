"""Login and logout pages (ADR 0004).

The routes only translate between HTTP and the AuthService: read the form and the
cookies, call the service, set or clear cookies, pick the page or redirect. Every
rule about passwords and sessions lives in the service.
"""

from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response

from app.core.config import Settings
from app.core.errors import InvalidCredentials
from app.core.security import new_token
from app.services.auth import AuthService, ClientInfo
from app.web.deps import AppSettings, MaybeSession, get_auth_service, verify_csrf
from app.web.forms import FORM_EXPIRED, FormCsrf
from app.web.templating import templates

router = APIRouter(tags=["auth"])

Auth = Annotated[AuthService, Depends(get_auth_service)]

LOGIN_CSRF = FormCsrf(cookie="agentcare_login_csrf", path="/login")

# Generous limits that no real email or password reaches. They stop someone sending
# megabytes as a "password", which Argon2 would then spend real work hashing.
EMAIL_MAX_LENGTH = 254
PASSWORD_MAX_LENGTH = 1024


def safe_next(target: str | None) -> str:
    """Return `target` if it is a path on this site, otherwise the home page.

    Without this check, a link like /login?next=https://evil.example would send the
    user to another site right after they sign in (an "open redirect"). Browsers read
    "//evil.example" and "/\\evil.example" as other sites too, so those are refused.
    """
    if target and target.startswith("/") and not target.startswith(("//", "/\\")):
        return target
    return "/"


def client_info(request: Request) -> ClientInfo:
    """The caller's IP address and browser, as stored on the session.

    request.client is the TCP peer. Behind nginx in production that would be nginx
    itself, unless uvicorn runs with --proxy-headers and trusts nginx's
    X-Forwarded-For header (ADR 0004 / deployment notes).
    """
    address: IPv4Address | IPv6Address | None = None
    if request.client is not None:
        try:
            address = ip_address(request.client.host)
        except ValueError:
            address = None  # some test clients report a name, not an address
    return ClientInfo(ip_address=address, user_agent=request.headers.get("user-agent"))


def render_login(
    request: Request,
    settings: Settings,
    *,
    next_url: str,
    email: str = "",
    error: str | None = None,
    notice: str | None = None,
    status_code: int = 200,
) -> Response:
    """Render the login form with a fresh login-CSRF token in the form and the cookie."""
    csrf = new_token()
    response = templates.TemplateResponse(
        request,
        "auth/login.html",
        {
            "csrf_token": csrf,
            "next": next_url,
            "email": email,
            "error": error,
            "notice": notice,
            "current": None,
        },
        status_code=status_code,
    )
    LOGIN_CSRF.set_cookie(response, csrf, settings)
    return response


@router.get("/login")
async def login_page(
    request: Request,
    settings: AppSettings,
    current: MaybeSession,
    next: str = "/",
    password_saved: bool = False,
) -> Response:
    if current is not None:
        # Already signed in: no reason to show the form.
        return RedirectResponse(safe_next(next), status_code=303)
    # Set after activating an account or resetting a password. Someone could add it to the
    # address by hand; all they would get is this sentence.
    notice = "Your password is saved. You can sign in now." if password_saved else None
    return render_login(request, settings, next_url=safe_next(next), notice=notice)


@router.post("/login")
async def login(
    request: Request,
    settings: AppSettings,
    auth: Auth,
    email: Annotated[str, Form(max_length=EMAIL_MAX_LENGTH)],
    password: Annotated[str, Form(max_length=PASSWORD_MAX_LENGTH)],
    csrf_token: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/",
) -> Response:
    next_url = safe_next(next)
    if not LOGIN_CSRF.matches(request, csrf_token):
        return render_login(
            request, settings, next_url=next_url, email=email, error=FORM_EXPIRED, status_code=400
        )

    try:
        result = await auth.login(email, password, client_info(request))
    except InvalidCredentials as exc:
        # Show the form again with the email kept (never the password).
        return render_login(
            request, settings, next_url=next_url, email=email, error=exc.message, status_code=400
        )

    # 303 See Other: after a POST, the browser follows with a GET (Post/Redirect/Get),
    # so pressing Refresh doesn't submit the password again.
    response = RedirectResponse(next_url, status_code=303)
    response.set_cookie(
        settings.session_cookie_name,
        result.session_token,
        # The browser drops the cookie when the session's absolute lifetime ends.
        # The idle timeout is enforced on the server.
        max_age=int(settings.session_lifetime.total_seconds()),
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    LOGIN_CSRF.delete_cookie(response)
    return response


@router.post("/logout", dependencies=[Depends(verify_csrf)])
async def logout(request: Request, settings: AppSettings, auth: Auth) -> Response:
    """Sign out: delete the session row and the cookie.

    POST, not GET, with a CSRF check: a GET could be triggered by any <img> tag on
    another site and sign the user out without their knowledge.
    """
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        await auth.logout(token)
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return response
