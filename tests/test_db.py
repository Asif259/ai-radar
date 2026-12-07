from intel import db


def item(**kw):
    base = {
        "source": "rss",
        "source_id": "a1",
        "title": "Agents everywhere",
        "url": "https://example.com/a1",
        "author": "x",
        "description": "about agents",
        "published_at": "2026-12-01T00:00:00+00:00",
        "engagement": 10,
        "extra": {"feed": "F"},
    }
    base.update(kw)
    return base


def test_upsert_twice_no_duplicates(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(engagement=10)])
    db.upsert_items(conn, [item(engagement=20)])
    rows = db.all_items(conn)
    assert len(rows) == 1
    assert rows[0]["engagement"] == 20
    assert rows[0]["extra"] == {"feed": "F"}


def test_fts_finds_updated_description(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item()])
    db.upsert_items(conn, [item(description="vector database")])
    hits = db.query_items(conn, search="vector")
    assert [h["source_id"] for h in hits] == ["a1"]
    assert db.query_items(conn, search="agents") != []  # title still indexed


def test_search_special_chars_do_not_raise(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item()])
    for s in ['"AI/ML"', "c++", "-agent", '"', "   ", "NOT", "a*"]:
        assert isinstance(db.query_items(conn, search=s), list)


def test_filters(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [
        item(source="rss", source_id="1", published_at="2026-11-01T00:00:00+00:00"),
        item(source="github", source_id="2", published_at="2026-12-05T00:00:00+00:00"),
    ])
    assert [r["source_id"] for r in db.query_items(conn, sources=["rss"])] == ["1"]
    assert [r["source_id"] for r in db.query_items(conn, since="2026-12-01")] == ["2"]
    assert [r["source_id"] for r in db.query_items(conn, until="2026-11-30")] == ["1"]
    assert db.query_items(conn, categories=["agents"]) == []
    db.set_derived(conn, [(r["id"], "agents", 50.0) for r in db.all_items(conn)])
    assert len(db.query_items(conn, categories=["agents"])) == 2


def test_log_run_and_last_runs(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.log_run(conn, "rss", "2026-12-01T00:00:00", "2026-12-01T00:01:00", True, 5, None)
    db.log_run(conn, "rss", "2026-12-02T00:00:00", "2026-12-02T00:01:00", False, 0, "boom")
    runs = db.last_runs(conn)
    assert len(runs) == 1
    assert runs[0]["error"] == "boom" and runs[0]["ok"] == 0


def test_skipped_runs_recorded(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.log_run(conn, "reddit", "2026-12-01T00:00:00", "2026-12-01T00:00:01", False, 0, "no key", skipped=True)
    assert db.last_runs(conn)[0]["skipped"] == 1


def test_connect_migrates_old_runs_table(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, source TEXT NOT NULL, started_at TEXT NOT NULL,"
                " finished_at TEXT NOT NULL, ok INTEGER NOT NULL, items INTEGER NOT NULL, error TEXT)")
    old.commit(); old.close()
    conn = db.connect(path)
    db.log_run(conn, "rss", "a", "b", True, 1, None)
    assert db.last_runs(conn)[0]["skipped"] == 0


def test_upsert_updates_github_date_but_not_rss(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(source="github", source_id="g"), item(source="rss", source_id="r")])
    later = "2026-12-06T00:00:00+00:00"
    db.upsert_items(conn, [item(source="github", source_id="g", published_at=later),
                           item(source="rss", source_id="r", published_at=later)])
    dates = {i["source"]: i["published_at"] for i in db.all_items(conn)}
    assert dates == {"github": later, "rss": "2026-12-01T00:00:00+00:00"}


def test_snapshot_one_per_item_per_day(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(engagement=10)], day="2026-12-01")
    db.upsert_items(conn, [item(engagement=15)], day="2026-12-01")  # same day: latest wins
    db.upsert_items(conn, [item(engagement=30)], day="2026-12-02")
    db.upsert_items(conn, [item(source_id="rss-none", engagement=None)], day="2026-12-02")
    rows = conn.execute("SELECT source_id, day, engagement FROM snapshots ORDER BY day").fetchall()
    assert [tuple(r) for r in rows] == [("a1", "2026-12-01", 15), ("a1", "2026-12-02", 30)]


def test_growth_over_window(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_items(conn, [item(source_id="up", engagement=100), item(source_id="flat", engagement=50),
                           item(source_id="old", engagement=1)], day="2026-12-01")
    db.upsert_items(conn, [item(source_id="up", engagement=150)], day="2026-12-05")
    db.upsert_items(conn, [item(source_id="up", engagement=200), item(source_id="flat", engagement=50)],
                    day="2026-12-07")
    db.upsert_items(conn, [item(source_id="new", engagement=7)], day="2026-12-07")  # one day only
    got = {g["source_id"]: g for g in db.growth(conn, since="2026-12-02")}
    assert set(got) == {"up"}  # flat/old/new have no second day inside the window
    assert got["up"]["start"] == 150 and got["up"]["end"] == 200 and got["up"]["since"] == "2026-12-05"
    got = {g["source_id"]: g for g in db.growth(conn, since="2026-12-01")}
    assert got["up"]["start"] == 100 and got["flat"]["end"] == 50
