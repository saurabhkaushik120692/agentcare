"""The one Jinja2 environment the web layer renders pages with."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from fastapi.templating import Jinja2Templates

from app.core.permissions import Perm

# Templates live next to this file, so the path works whatever folder the app
# is started from. Autoescaping is on for .html files, so values put into a page
# (names, messages) cannot inject HTML or scripts.
TEMPLATES_DIR = Path(__file__).parent / "templates"


def time_ago(moment: datetime) -> str:
    """Write a past time as "5 minutes ago". No time zone needed, unlike "14:05"."""
    minutes = int((datetime.now(UTC) - moment).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    # The largest unit that fits: 26 hours is "1 day ago".
    for size, unit in ((60 * 24, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            count = minutes // size
            return f"{count} {unit}{'s' if count > 1 else ''} ago"
    raise AssertionError("unreachable: minutes is at least 1")


templates = Jinja2Templates(directory=TEMPLATES_DIR)
# A filter is a function used with a bar in a template: {{ email.sent_at|time_ago }}
templates.env.filters["time_ago"] = time_ago
# A global is available in every template without passing it from each route.
# (Jinja2's types list only its own globals, hence the ignore.)
templates.env.globals["Perm"] = Perm  # pyright: ignore[reportArgumentType]


def render_private(
    request: Request, template: str, context: dict[str, Any], status_code: int = 200
) -> Response:
    """Render a page that shows a patient's data."""
    return templates.TemplateResponse(
        request,
        template,
        context,
        status_code=status_code,
        # Computers are shared, at the front desk and at home. Without this, the Back button
        # could show the page from the browser's cache after signing out.
        headers={"Cache-Control": "no-store"},
    )
