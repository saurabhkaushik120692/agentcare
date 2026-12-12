"""The one Jinja2 environment the web layer renders pages with."""

from pathlib import Path

from fastapi.templating import Jinja2Templates

# Templates live next to this file, so the path works whatever folder the app
# is started from. Autoescaping is on for .html files, so values put into a page
# (names, messages) cannot inject HTML or scripts.
TEMPLATES_DIR = Path(__file__).parent / "templates"

templates = Jinja2Templates(directory=TEMPLATES_DIR)
