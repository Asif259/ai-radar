"""Regression tests for the security audit leads (run-1). No network: MockTransport and fixtures only."""
import json
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import httpx
import pytest

from aiengine import ContentError, Engine, ProviderError, parse_json, providers
from intel import collect, db, enrich
from intel.sources import rss

FEED = {"name": "F", "url": "https://feed.invalid/rss"}


def feed_xml(body: str) -> bytes:
    return f'<rss version="2.0"><channel><title>t</title>{body}</channel></rss>'.encode()


def client_returning(content=b"", status=200, **kw):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status, content=content, **kw)))


def parse(body: str):
    return rss.normalize(feedparser.parse(feed_xml(body)), {}, FEED)


# --- newsletter collector ---

def test_feed_body_naming_a_local_file_is_not_opened(tmp_path):
    target = tmp_path / "local.xml"
    target.write_bytes(feed_xml("<item><title>SECRET</title><link>https://x/1</link></item>"))
    got = rss.fetch({"rss": {"feeds": [FEED]}}, {}, client_returning(str(target).encode()))
    assert got == []


@pytest.mark.parametrize("link", ["javascript:alert(1)", "data:text/html,x", "file:///etc/hosts", "JaVaScRiPt:x"])
def test_non_web_links_are_dropped(link):
    assert parse(f"<item><title>a</title><guid isPermaLink='false'>g</guid><link>{link}</link></item>")[0]["url"] == ""


def test_web_links_kept():
    assert parse("<item><title>a</title><link>https://x/1</link></item>")[0]["url"] == "https://x/1"


def test_future_date_clamped_and_fields_capped():
    item = parse("<item><title>" + "t" * 5000 + "</title><link>https://x/1</link>"
                 "<description>" + "d" * 50000 + "</description>"
                 "<pubDate>Mon, 01 Jan 2099 00:00:00 GMT</pubDate></item>")[0]
    assert datetime.fromisoformat(item["published_at"]) <= datetime.now(timezone.utc)
    assert len(item["title"]) == 300 and len(item["description"]) == 5000


def test_entries_per_feed_capped():
    body = "".join(f"<item><title>{n}</title><link>https://x/{n}</link></item>" for n in range(500))
    assert len(parse(body)) == 200


def test_oversized_feed_rejected(monkeypatch):
    monkeypatch.setattr(rss, "MAX_BYTES", 1000)
    with pytest.raises(RuntimeError, match="too large"):
        rss.fetch({"rss": {"feeds": [FEED]}}, {}, client_returning(b"x" * 5000))


def test_slow_feed_hits_total_deadline(monkeypatch):
    monkeypatch.setattr(rss, "DEADLINE_S", -1)
    with pytest.raises(RuntimeError, match="too slow"):
        rss.fetch({"rss": {"feeds": [FEED]}}, {}, client_returning(feed_xml("")))


def test_control_characters_stripped_from_errors(caplog):
    c = client_returning(status=500, extensions={"reason_phrase": b"\x1b]0;x\x07\x1b[2Kfake"})
    with pytest.raises(RuntimeError) as exc:
        rss.fetch({"rss": {"feeds": [FEED]}}, {}, c)
    for text in (str(exc.value), caplog.text.replace("\n", " ")):
        assert "\x1b" not in text and "\x07" not in text


def test_one_feed_cannot_overwrite_another(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    base = {"source": "rss", "source_id": "same", "url": "https://a/1", "author": None, "description": None,
            "published_at": db.now_iso(), "engagement": None}
    db.upsert_items(conn, [{**base, "title": "A", "extra": {"feed": "A"}}])
    db.upsert_items(conn, [{**base, "title": "B", "extra": {"feed": "B"}}])
    assert [i["title"] for i in db.all_items(conn)] == ["A"]
    db.upsert_items(conn, [{**base, "title": "A2", "extra": {"feed": "A"}}])  # own feed still updates
    assert [i["title"] for i in db.all_items(conn)] == ["A2"]


# --- AI step ---

def item(n, **kw):
    return {"source": "github", "source_id": str(n), "title": f"t{n}", "url": "https://x", "author": None,
            "description": None, "published_at": db.now_iso(), "engagement": 1, "extra": {}, **kw}


class Fake:
    def __init__(self, fn):
        self.fn, self.prompts = fn, []

    def complete(self, system, prompt, max_tokens):
        self.prompts.append(prompt)
        out = self.fn(json.loads(prompt.split("<items>\n")[1].split("\n</items>")[0]))
        if isinstance(out, Exception):
            raise out
        return out


def engine(p):
    return Engine([{"id": "p", "kind": "x", "label": "P", "model": "m", "enabled": True}], factory=lambda c, h: p)


def rate(rows):
    return json.dumps({"items": [{"id": r["id"], "summary": "s", "category": "other", "rating": 5} for r in rows]})


def test_one_item_per_request_by_default(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(1), item(2)])
    p = Fake(rate)
    enrich.enrich(conn, {}, engine(p))
    assert len(p.prompts) == 2 and all(p_.count('"id"') == 1 for p_ in p.prompts)


def test_title_capped_in_prompt(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(1, title="z" * 100000)])
    p = Fake(rate)
    enrich.enrich(conn, {}, engine(p))
    assert len(p.prompts[0]) < 2000


def test_item_that_keeps_failing_leaves_the_queue(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(1)])
    for _ in range(enrich.MAX_ATTEMPTS):
        enrich.enrich(conn, {}, engine(Fake(lambda rows: "not json")))
    assert db.unrated(conn, 10) == []


def test_provider_outage_does_not_use_up_attempts(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(1)])
    for _ in range(5):
        enrich.enrich(conn, {}, engine(Fake(lambda rows: ProviderError("HTTP 429"))))
    assert len(db.unrated(conn, 10)) == 1


# --- engine ---

def test_provider_response_size_and_time_limits(monkeypatch):
    big = client_returning(b"x" * 5000)
    monkeypatch.setattr(providers, "MAX_BYTES", 1000)
    with pytest.raises(ProviderError, match="too large"):
        providers.OpenAICompat("http://x/v1", None, "m", big).complete("s", "u", 5)
    monkeypatch.setattr(providers, "MAX_BYTES", 10**7)
    monkeypatch.setattr(providers, "DEADLINE_S", -1)
    with pytest.raises(ProviderError, match="too slow"):
        providers.Gemini("k", "m", big).complete("s", "u", 5)


def test_parse_json_bounded_on_hostile_reply():
    import time
    start = time.monotonic()
    with pytest.raises(ContentError):
        parse_json("```" + " " * 100_000 + "x" * 100_000)
    assert time.monotonic() - start < 2
    with pytest.raises(ContentError, match="too long"):
        parse_json("x" * 1_000_001)
    assert parse_json('```json\n  {"a": 1}\n```') == {"a": 1}


# --- dashboard server ---

def test_streamlit_config_hardened():
    cfg = tomllib.loads(Path(".streamlit/config.toml").read_text())
    assert cfg["server"]["allowedHosts"] == ["localhost", "127.0.0.1"]
    assert cfg["client"]["disableDataExport"] is True


@pytest.mark.parametrize("origin,ok", [
    (None, True), ("http://localhost:8501", True), ("http://127.0.0.1:8501", True),
    ("http://localhost:3000", False), ("http://evil.example:8501", False), ("null", False),
])
def test_origin_check(origin, ok):
    from intel.guard import origin_allowed
    assert origin_allowed(origin, 8501) is ok


def test_server_refuses_framing():
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient

    from server import NoFraming
    app = Starlette(routes=[Route("/", lambda r: PlainTextResponse("ok"))])
    headers = TestClient(NoFraming(app)).get("/").headers
    assert headers["content-security-policy"] == "frame-ancestors 'none'" and headers["x-frame-options"] == "DENY"


APP = str(Path(__file__).parent.parent / "app.py")


def test_dashboard_password(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("INTEL_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("INTEL_PROVIDERS", str(tmp_path / "p.json"))
    monkeypatch.setenv("DASHBOARD_PASSWORD", "hunter2-test")
    at = AppTest.from_file(APP).run(timeout=30)
    assert not at.button  # nothing to click before signing in
    at.text_input(key="password").input("wrong").run(timeout=30)
    assert not at.button
    at.text_input(key="password").input("hunter2-test").run(timeout=30)
    assert at.button(key="refresh") and not at.exception


def test_delete_provider_needs_confirmation(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from aiengine import ProviderStore
    path = tmp_path / "p.json"
    monkeypatch.setenv("INTEL_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("INTEL_PROVIDERS", str(path))
    ProviderStore(path).upsert({"id": "g", "kind": "gemini", "label": "G", "api_key": "k", "model": "m",
                                "enabled": False})
    at = AppTest.from_file(APP).run(timeout=30)
    at.button(key="ai_providers").click().run(timeout=30)
    at.button(key="del_g").click().run(timeout=30)
    assert ProviderStore(path).load()  # still there
