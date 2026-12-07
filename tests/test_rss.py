from datetime import datetime
from pathlib import Path

import feedparser
import httpx

from intel.sources import rss
from intel.text import strip_html

FIX = Path(__file__).parent / "fixtures" / "rss_sample.xml"
FEED = {"name": "Sample", "url": "https://example.com/feed", "weight": 70}


def items():
    return rss.normalize(feedparser.parse(FIX.read_bytes()), {}, FEED)


def test_rss_normalize_fields():
    got = items()
    assert [i["source_id"] for i in got] == ["post-1", "post-2"]  # duplicate guid dropped
    first = got[0]
    assert first["source"] == "rss"
    assert first["title"] == "MCP servers are everywhere"
    assert first["url"] == "https://example.com/mcp"
    assert first["engagement"] is None
    assert first["extra"] == {"feed": "Sample", "weight": 70}
    assert first["published_at"].startswith("2026-11-30T10:00:00")


def test_rss_html_stripped():
    desc = items()[0]["description"]
    assert "<" not in desc
    assert desc == "Agents now talk to tools & data — fast."


def test_rss_missing_date_falls_back():
    pub = items()[1]["published_at"]
    assert datetime.fromisoformat(pub).tzinfo is not None


def test_strip_html_none_and_empty():
    assert strip_html(None) is None
    assert strip_html("  <p> </p> ") is None


def test_rss_fetch_bad_feed_skipped():
    def handler(req):
        if "bad" in str(req.url):
            return httpx.Response(500)
        return httpx.Response(200, content=FIX.read_bytes())

    cfg = {"rss": {"feeds": [{"name": "Bad", "url": "https://bad.example/feed"}, FEED]}}
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = rss.fetch(cfg, {}, client)
    assert len(got) == 2


def test_rss_all_feeds_failing_raises():
    cfg = {"rss": {"feeds": [{"name": "A", "url": "https://a.example/feed"}, {"name": "B", "url": "https://b.example/feed"}]}}
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(403))) as client:
        try:
            rss.fetch(cfg, {}, client)
        except RuntimeError as exc:
            assert "2 of 2 feeds failed" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


def test_strip_html_no_double_unescape_and_drops_script_style():
    assert strip_html("&amp;lt;b&amp;gt;") == "&lt;b&gt;"
    assert strip_html("<style>p{}</style><script>x()</script>hi") == "hi"


def test_plain_text_keeps_tag_like_words():
    from intel.text import plain_text
    assert plain_text("C++ <vector> tutorial") == "C++ <vector> tutorial"
    assert plain_text("Claude &amp; MCP\n  fast") == "Claude & MCP fast"
    assert plain_text("  ") is None and plain_text(None) is None
