"""Tests for the auth dependencies: session cookie, require_user, require_perm, CSRF."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, Form
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.context import RequestContext
from app.core.permissions import Perm
from app.core.security import hash_token
from app.main import create_app
from app.models import Role
from app.schemas.auth import CurrentSession
from app.web.deps import SignedIn, get_ctx, get_db, require_perm, verify_csrf
from tests.support.factories import make_session, make_user

pytestmark = pytest.mark.anyio

COOKIE = "agentcare_session"
HTML = {"Accept": "text/html"}


@pytest.fixture
async def app_client(db_settings: Settings, db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """A client for an app with small test routes guarded by each dependency."""
    app: FastAPI = create_app(db_settings)

    async def use_test_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db] = use_test_session

    @app.get("/test/whoami")
    async def whoami(ctx: Annotated[RequestContext, Depends(get_ctx)]) -> dict[str, object]:
        actor = ctx.actor
        return {"user_id": actor.user_id if actor else None, "has_request_id": bool(ctx.request_id)}

    @app.get("/test/signed-in")
    async def signed_in(current: SignedIn) -> dict[str, object]:
        return {"user_id": current.user_id}

    @app.get("/test/users")
    async def manage_users(
        current: Annotated[CurrentSession, Depends(require_perm(Perm.MANAGE_USERS))],
    ) -> dict[str, object]:
        return {"user_id": current.user_id}

    @app.post("/test/action", dependencies=[Depends(verify_csrf)])
    async def action(note: Annotated[str, Form()] = "") -> dict[str, str]:
        return {"note": note}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await app.state.engine.dispose()


async def sign_in(
    db_session: AsyncSession, client: AsyncClient, role: Role = Role.PATIENT, **session: object
) -> tuple[int, str]:
    """Save a user with a session, put its token in the client's cookie jar.

    Returns the user's id and the session's CSRF token.
    """
    token = f"token-{role}"
    user = make_user(f"{role}@example.com", role=role)
    row = make_session(user, token_hash=hash_token(token), csrf_token="csrf-123", **session)
    db_session.add(row)
    await db_session.flush()
    client.cookies.set(COOKIE, token)
    return user.id, row.csrf_token


# --- reading the session -----------------------------------------------------------


async def test_anonymous_request_has_no_actor(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/whoami")

    assert response.json() == {"user_id": None, "has_request_id": True}


async def test_session_cookie_becomes_the_actor(
    app_client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, _ = await sign_in(db_session, app_client)

    response = await app_client.get("/test/whoami")

    assert response.json() == {"user_id": user_id, "has_request_id": True}


async def test_unknown_cookie_is_treated_as_anonymous(app_client: AsyncClient) -> None:
    app_client.cookies.set(COOKIE, "made-up")

    response = await app_client.get("/test/whoami")

    assert response.json()["user_id"] is None


# --- require_user ------------------------------------------------------------------


async def test_require_user_gives_json_clients_401(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/signed-in")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


async def test_require_user_sends_browsers_to_login_with_next(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/signed-in?tab=2", headers=HTML)

    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Ftest%2Fsigned-in%3Ftab%3D2"


async def test_require_user_lets_a_signed_in_user_through(
    app_client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, _ = await sign_in(db_session, app_client)

    response = await app_client.get("/test/signed-in")

    assert response.json() == {"user_id": user_id}


async def test_an_expired_session_counts_as_signed_out(
    app_client: AsyncClient, db_session: AsyncSession
) -> None:
    await sign_in(db_session, app_client, expires_at=datetime.now(UTC) - timedelta(seconds=1))

    response = await app_client.get("/test/signed-in")

    assert response.status_code == 401


# --- require_perm ------------------------------------------------------------------


async def test_require_perm_lets_an_allowed_role_through(
    app_client: AsyncClient, db_session: AsyncSession
) -> None:
    user_id, _ = await sign_in(db_session, app_client, Role.ADMIN)

    response = await app_client.get("/test/users")

    assert response.json() == {"user_id": user_id}


@pytest.mark.parametrize("role", [Role.PATIENT, Role.STAFF, Role.DOCTOR])
async def test_require_perm_refuses_other_roles_with_403(
    app_client: AsyncClient, db_session: AsyncSession, role: Role
) -> None:
    await sign_in(db_session, app_client, role)

    response = await app_client.get("/test/users")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


async def test_require_perm_asks_anonymous_users_to_sign_in(app_client: AsyncClient) -> None:
    response = await app_client.get("/test/users")

    assert response.status_code == 401


# --- verify_csrf -------------------------------------------------------------------


async def test_post_with_the_right_csrf_field_succeeds(
    app_client: AsyncClient, db_session: AsyncSession
) -> None:
    _, csrf = await sign_in(db_session, app_client)

    response = await app_client.post("/test/action", data={"csrf_token": csrf, "note": "hi"})

    assert response.status_code == 200
    # The route's own Form() field still works after verify_csrf read the form.
    assert response.json() == {"note": "hi"}


async def test_post_with_the_right_csrf_header_succeeds(
    app_client: AsyncClient, db_session: AsyncSession
) -> None:
    _, csrf = await sign_in(db_session, app_client)

    response = await app_client.post("/test/action", headers={"X-CSRF-Token": csrf})

    assert response.status_code == 200


@pytest.mark.parametrize("data", [{}, {"csrf_token": "wrong"}, {"csrf_token": ""}])
async def test_post_without_the_right_csrf_token_is_refused(
    app_client: AsyncClient, db_session: AsyncSession, data: dict[str, str]
) -> None:
    await sign_in(db_session, app_client)

    response = await app_client.post("/test/action", data=data)

    assert response.status_code == 403
    assert "expired" in response.json()["error"]["message"]


async def test_post_while_signed_out_asks_to_sign_in(app_client: AsyncClient) -> None:
    response = await app_client.post("/test/action", data={"csrf_token": "anything"})

    assert response.status_code == 401
