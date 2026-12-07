from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx

from intel import collect, db
from intel.sources import SourceSkipped


def recent(days=1):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def good_item(source_id="1", days=1):
    return {
        "source": "good", "source_id": source_id, "title": "t", "url": "u", "author": None,
        "description": None, "published_at": recent(days), "engagement": 1, "extra": {},
    }


def fake(name, fn):
    return SimpleNamespace(NAME=name, fetch=fn)


def raise_429(cfg, env, client):
    req = httpx.Request("GET", "https://x")
    raise httpx.HTTPStatusError("429 Too Many Requests", request=req, response=httpx.Response(429, request=req))


def test_collect_one_source_fails_others_run(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "SOURCES", {
        "bad": fake("bad", raise_429),
        "good": fake("good", lambda c, e, cl: [good_item()]),
    })
    conn = db.connect(tmp_path / "t.db")
    res = collect.run(conn, {}, {})
    assert res["bad"]["ok"] is False and "429" in res["bad"]["error"]
    assert res["good"] == {"ok": True, "items": 1, "error": None, "skipped": False}
    assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 2


def test_collect_skipped_source(tmp_path, monkeypatch):
    def skip(cfg, env, client):
        raise SourceSkipped("no key")

    monkeypatch.setattr(collect, "SOURCES", {
        "s": fake("s", skip),
        "good": fake("good", lambda c, e, cl: [good_item()]),
    })
    conn = db.connect(tmp_path / "t.db")
    res = collect.run(conn, {}, {})
    assert res["s"]["skipped"] is True and res["s"]["error"] == "no key"
    assert res["good"]["ok"] is True


def test_collect_drops_items_older_than_30_days(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "SOURCES", {
        "good": fake("good", lambda c, e, cl: [good_item("new", 1), good_item("old", 45)]),
    })
    conn = db.connect(tmp_path / "t.db")
    res = collect.run(conn, {}, {})
    assert res["good"]["items"] == 1
    assert [i["source_id"] for i in db.all_items(conn)] == ["new"]


def test_collect_only_named_sources(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(collect, "SOURCES", {
        "a": fake("a", lambda c, e, cl: called.append("a") or []),
        "b": fake("b", lambda c, e, cl: called.append("b") or []),
    })
    conn = db.connect(tmp_path / "t.db")
    collect.run(conn, {}, {}, names=["b"])
    assert called == ["b"]


def test_collect_bad_date_drops_item_not_source(tmp_path, monkeypatch):
    bad = good_item("bad")
    bad["published_at"] = "not a date"
    monkeypatch.setattr(collect, "SOURCES", {"good": fake("good", lambda c, e, cl: [good_item("ok"), bad])})
    conn = db.connect(tmp_path / "t.db")
    res = collect.run(conn, {}, {})
    assert res["good"]["ok"] is True and res["good"]["items"] == 1


def test_paths_do_not_depend_on_working_directory(tmp_path, monkeypatch):
    from intel import config
    monkeypatch.chdir(tmp_path)
    assert config.load()["topic"]["name"] == "AI tools"
    assert config.db_path().is_absolute()
