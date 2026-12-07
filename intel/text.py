import html
import re
from html.parser import HTMLParser


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data):
        self.parts.append(data)


def strip_html(s: str | None) -> str | None:
    """HTML or plain text -> plain text with collapsed whitespace; None if nothing is left."""
    if not s:
        return None
    p = _Text()
    p.feed(s)
    p.close()
    text = re.sub(r"\s+", " ", html.unescape("".join(p.parts))).strip()
    return text or None
