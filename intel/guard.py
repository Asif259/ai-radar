"""Who may use the dashboard. It has no accounts and can save API keys, so it checks the browser origin,
and optionally a password for Macs shared with other users."""

import hmac


def origin_allowed(origin: str | None, port: int) -> bool:
    """Streamlit only compares hostnames, so a page on another local port would pass. Require ours exactly.

    No Origin header means a non-browser client (browsers always send it on WebSockets).
    """
    return origin is None or origin in {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}


def password_ok(given: str, expected: str) -> bool:
    return hmac.compare_digest(given.encode(), expected.encode())
