from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from intel import db

APP = str(Path(__file__).parent.parent / "app.py")


def seed(path):
    now = datetime.now(timezone.utc)
    conn = db.connect(path)
    db.upsert_items(conn, [
        {"source": s, "source_id": str(n), "title": t, "url": f"https://x/{n}", "author": None,
         "description": None, "published_at": (now - timedelta(days=n)).isoformat(),
         "engagement": e, "extra": {}}
        for n, (s, t, e) in enumerate([
            ("github", "vector database for agents", 100),
            ("rss", "weekly newsletter", None),
            ("youtube", "local llm setup", 5000),
        ])
    ])
    db.set_derived(conn, [(i["id"], "agents", 75.0) for i in db.all_items(conn)])
    db.log_run(conn, "rss", "2026-12-07T00:00:00+00:00", "2026-12-07T00:01:00+00:00", True, 1, None)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("INTEL_DB", str(tmp_path / "t.db"))
    return tmp_path / "t.db"


def test_app_empty_db_renders(app):
    at = AppTest.from_file(APP).run(timeout=30)
    assert not at.exception
    assert len(at.info) == 1


def test_app_with_items_renders_table(app):
    seed(app)
    at = AppTest.from_file(APP).run(timeout=30)
    assert not at.exception
    assert len(at.dataframe[0].value) == 3


def test_app_search_filters(app):
    seed(app)
    at = AppTest.from_file(APP).run(timeout=30)
    at.text_input(key="search").input("vector").run(timeout=30)
    assert not at.exception
    assert list(at.dataframe[0].value["Title"]) == ["vector database for agents"]


def test_app_search_no_match_shows_message(app):
    seed(app)
    at = AppTest.from_file(APP).run(timeout=30)
    at.text_input(key="search").input('"zzz').run(timeout=30)
    assert not at.exception
    assert len(at.info) == 1


def test_app_sources_ok_ignores_skipped(app):
    seed(app)
    conn = db.connect(app)
    db.log_run(conn, "reddit", "2026-12-07T00:00:00+00:00", "2026-12-07T00:00:01+00:00", False, 0, "no key",
               skipped=True)
    at = AppTest.from_file(APP).run(timeout=30)
    ok = next(m for m in at.metric if m.label == "Sources ok")
    assert ok.value == "1 / 1"


def test_app_default_date_range_ends_utc_today(app, monkeypatch):
    import time
    monkeypatch.setenv("TZ", "Etc/GMT+12")  # UTC-12: local date is usually a day behind UTC
    time.tzset()
    try:
        at = AppTest.from_file(APP).run(timeout=30)
        assert at.date_input(key="dates").value[1] == datetime.now(timezone.utc).date()
    finally:
        monkeypatch.undo()
        time.tzset()


def test_app_refresh_shows_new_categories_and_results(app, monkeypatch):
    from intel import collect

    def fake_run(conn, cfg, env, names=None, client=None, **kw):
        seed(app)
        return {"rss": {"ok": True, "items": 3, "error": None, "skipped": False}}

    monkeypatch.setattr(collect, "run", fake_run)
    at = AppTest.from_file(APP).run(timeout=30)
    at.button(key="refresh").click().run(timeout=30)
    assert not at.exception
    assert "agents" in at.multiselect(key="categories").options
    assert any("3 items" in m.value for m in at.markdown)


def test_app_fastest_growing_table(app):
    conn = db.connect(app)
    base = {"title": "fast repo", "url": "https://x/f", "author": None, "description": None,
            "published_at": datetime.now(timezone.utc).isoformat(), "extra": {}}
    today = datetime.now(timezone.utc).date()
    db.upsert_items(conn, [{**base, "source": "github", "source_id": "f", "engagement": 100}],
                    day=str(today - timedelta(days=3)))
    db.upsert_items(conn, [{**base, "source": "github", "source_id": "f", "engagement": 160}], day=str(today))
    db.set_derived(conn, [(i["id"], "agents", 50.0) for i in db.all_items(conn)])
    at = AppTest.from_file(APP).run(timeout=30)
    assert not at.exception
    growing = next(d.value for d in at.dataframe if "Gain" in d.value.columns)
    assert list(growing["Title"]) == ["fast repo"] and list(growing["Gain"]) == [60]


def test_app_never_sends_saved_keys_to_browser(app, tmp_path, monkeypatch):
    from aiengine import ProviderStore
    path = tmp_path / "providers.json"
    monkeypatch.setenv("INTEL_PROVIDERS", str(path))
    ProviderStore(path).upsert({"id": "g", "kind": "gemini", "label": "Gemini", "api_key": "SECRET-XYZ-123",
                                "model": "m", "enabled": True})
    seed(app)
    at = AppTest.from_file(APP).run(timeout=30)
    at.button(key="ai_providers").click().run(timeout=30)
    assert not at.exception
    page = everything_sent(at)
    assert "Gemini" in page  # the dialog rendered the provider row
    assert "SECRET-XYZ" not in page


def everything_sent(at) -> str:
    """Raw data of every element on the page: what the browser would receive."""
    out, stack = [], [at._tree]
    while stack:
        node = stack.pop()
        out.append(str(getattr(node, "proto", "")))
        stack.extend(getattr(node, "children", {}).values())
    return "".join(out)


def test_provider_test_button_shows_result(app, tmp_path, monkeypatch):
    from aiengine import ProviderStore
    path = tmp_path / "providers.json"
    monkeypatch.setenv("INTEL_PROVIDERS", str(path))
    ProviderStore(path).upsert({"id": "o", "kind": "openai_compat", "label": "Local", "model": "m",
                                "base_url": "http://127.0.0.1:9/v1", "enabled": False})
    seed(app)
    at = AppTest.from_file(APP).run(timeout=30)
    at.button(key="ai_providers").click().run(timeout=30)
    at.button(key="test_o").click().run(timeout=30)
    assert not at.exception
    assert any("openai_compat" in e.value for e in at.error)
