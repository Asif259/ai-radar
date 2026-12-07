import html
import re
from html.parser import HTMLParser


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)  # entities decoded once, here
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _squash(s: str) -> str | None:
    return re.sub(r"\s+", " ", s).strip() or None


def strip_html(s: str | None) -> str | None:
    """HTML (e.g. RSS summaries) -> plain text with collapsed whitespace; None if nothing is left."""
    if not s:
        return None
    p = _Text()
    p.feed(s)
    p.close()
    return _squash("".join(p.parts))


def plain_text(s: str | None) -> str | None:
    """Plain text that may hold HTML entities (API fields): decode entities, keep '<vector>'-like text."""
    return _squash(html.unescape(s)) if s else None
