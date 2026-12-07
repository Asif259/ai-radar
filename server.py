"""Entry point for the dashboard:  uv run streamlit run server.py

Same app as app.py, plus headers that stop other websites showing it inside a frame (clickjacking),
the creator credit in the page <head>, and /humans.txt.
"""

import os
import shutil
import tempfile
from pathlib import Path

import streamlit

from starlette.middleware import Middleware
from starlette.responses import FileResponse, HTMLResponse
from starlette.routing import Route
from streamlit.starlette import App

# Only scripts/deploy.sh creates this snapshot, so its presence means "this is the hosted copy".
SNAPSHOT = Path(__file__).parent / "data" / "public.db"
if SNAPSHOT.exists():
    # The host's disk is read-only except the temp folder, and SQLite needs to write beside the database.
    copy = Path(tempfile.gettempdir()) / "ai-radar.db"
    shutil.copyfile(SNAPSHOT, copy)
    os.environ.update(INTEL_DB=str(copy), INTEL_PUBLIC="1")

CREDIT = ('<!-- Designed & built by Moh Asraful Hasan Asif -->\n'
          '<meta name="author" content="Moh Asraful Hasan Asif">')
# Streamlit owns the HTML page and has no setting for <head>, so serve its index with the tags added.
INDEX = (Path(streamlit.__file__).parent / "static" / "index.html").read_text().replace(
    "<head>", f"<head>\n{CREDIT}", 1)


async def index(request):
    return HTMLResponse(INDEX, headers={"cache-control": "no-cache"})


async def humans(request):
    return FileResponse(Path(__file__).with_name("humans.txt"), media_type="text/plain")


class NoFraming:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []),
                                      (b"content-security-policy", b"frame-ancestors 'none'"),
                                      (b"x-frame-options", b"DENY")]
            await send(message)

        await self.app(scope, receive, with_headers if scope["type"] == "http" else send)


app = App("app.py", routes=[Route("/", index), Route("/humans.txt", humans)],
          middleware=[Middleware(NoFraming)])
