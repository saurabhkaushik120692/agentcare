"""The signed-in home page, the same for every role for now."""

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.web.deps import SignedIn
from app.web.templating import templates

router = APIRouter(tags=["home"])


@router.get("/")
async def home(request: Request, current: SignedIn) -> Response:
    # SignedIn sends anonymous browsers to /login?next=/ (see app/web/errors.py).
    return templates.TemplateResponse(request, "home.html", {"current": current})
