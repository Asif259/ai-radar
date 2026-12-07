"""SQLite store: one `items` table for every source, FTS5 search, and a `runs` log."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id            INTEGER PRIMARY KEY,
  source        TEXT NOT NULL,
  source_id     TEXT NOT NULL,
  title         TEXT NOT NULL,
  url           TEXT NOT NULL,
  author        TEXT,
  description   TEXT,
  published_at  TEXT NOT NULL,
  collected_at  TEXT NOT NULL,
  engagement    INTEGER,
  category      TEXT,
  quality_score REAL,
  extra         TEXT,
  UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS items_published ON items(published_at);

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts
  USING fts5(title, description, content='items', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
  INSERT INTO items_fts(rowid, title, description) VALUES (new.id, new.title, new.description);
END;
CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, description) VALUES ('delete', old.id, old.title, old.description);
END;
CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE OF title, description ON items BEGIN
  INSERT INTO items_fts(items_fts, rowid, title, description) VALUES ('delete', old.id, old.title, old.description);
  INSERT INTO items_fts(rowid, title, description) VALUES (new.id, new.title, new.description);
END;

CREATE TABLE IF NOT EXISTS runs (
  id          INTEGER PRIMARY KEY,
  source      TEXT NOT NULL,
  started_at  TEXT NOT NULL,
  finished_at TEXT NOT NULL,
  ok          INTEGER NOT NULL,
  items       INTEGER NOT NULL,
  error       TEXT,
  skipped     INTEGER NOT NULL DEFAULT 0
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path = "data/intel.db") -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: Streamlit may call from a different thread than the one that opened it.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # Databases created before runs.skipped existed: add the column in place.
    if "skipped" not in {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}:
        conn.execute("ALTER TABLE runs ADD COLUMN skipped INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    return conn


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    if "extra" in d:
        d["extra"] = json.loads(d["extra"]) if d["extra"] else {}
    return d


def upsert_items(conn: sqlite3.Connection, items: list[dict]) -> int:
    ts = now_iso()
    rows = [
        (
            i["source"], i["source_id"], i["title"], i["url"], i.get("author"), i.get("description"),
            i["published_at"], ts, i.get("engagement"), json.dumps(i.get("extra") or {}),
        )
        for i in items
    ]
    with conn:
        conn.executemany(
            """INSERT INTO items (source, source_id, title, url, author, description,
                                  published_at, collected_at, engagement, extra)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (source, source_id) DO UPDATE SET
                 title = excluded.title, description = excluded.description,
                 engagement = excluded.engagement, extra = excluded.extra,
                 -- GitHub's date is its last push, which moves; other sources keep their first date
                 published_at = CASE WHEN excluded.source = 'github'
                                     THEN excluded.published_at ELSE items.published_at END,
                 collected_at = excluded.collected_at""",
            rows,
        )
    return len(rows)


def log_run(conn, source: str, started_at: str, finished_at: str, ok: bool, items: int, error: str | None,
            skipped: bool = False) -> None:
    with conn:
        conn.execute(
            "INSERT INTO runs (source, started_at, finished_at, ok, items, error, skipped)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (source, started_at, finished_at, int(ok), items, error, int(skipped)),
        )


def all_items(conn) -> list[dict]:
    return [_row(r) for r in conn.execute("SELECT * FROM items")]


def set_derived(conn, rows: list[tuple[int, str, float]]) -> None:
    with conn:
        conn.executemany(
            "UPDATE items SET category = ?, quality_score = ? WHERE id = ?",
            [(cat, score, id_) for id_, cat, score in rows],
        )


def fts_query(text: str | None) -> str | None:
    """Turn free text into a safe FTS5 query: every word quoted, so operators and symbols are literal."""
    if not text:
        return None
    tokens = [t.replace('"', "") for t in text.split()]
    tokens = [t for t in tokens if t]
    return " ".join(f'"{t}"' for t in tokens) or None


def query_items(
    conn,
    *,
    sources: list[str] | None = None,
    categories: list[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    search: str | None = None,
    limit: int = 1000,
) -> list[dict]:
    where, args = [], []
    if sources:
        where.append(f"i.source IN ({','.join('?' * len(sources))})")
        args += sources
    if categories:
        where.append(f"i.category IN ({','.join('?' * len(categories))})")
        args += categories
    if since:  # dates compared as YYYY-MM-DD, inclusive
        where.append("substr(i.published_at, 1, 10) >= ?")
        args.append(since[:10])
    if until:
        where.append("substr(i.published_at, 1, 10) <= ?")
        args.append(until[:10])
    q = fts_query(search)
    if q:
        where.append("i.id IN (SELECT rowid FROM items_fts WHERE items_fts MATCH ?)")
        args.append(q)
    sql = "SELECT i.* FROM items i"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY i.published_at DESC LIMIT ?"
    args.append(limit)
    return [_row(r) for r in conn.execute(sql, args)]


def last_runs(conn) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            """SELECT * FROM runs r WHERE id = (SELECT max(id) FROM runs WHERE source = r.source)
               ORDER BY source"""
        )
    ]
