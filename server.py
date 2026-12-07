"""Entry point for the dashboard:  uv run streamlit run server.py

Same app as app.py, plus headers that stop other websites showing it inside a frame (clickjacking).
"""

from starlette.middleware import Middleware
from streamlit.starlette import App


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


app = App("app.py", middleware=[Middleware(NoFraming)])
