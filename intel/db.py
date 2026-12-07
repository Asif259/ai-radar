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

-- One engagement reading per item per UTC day, to measure growth over time.
CREATE TABLE IF NOT EXISTS snapshots (
  source     TEXT NOT NULL,
  source_id  TEXT NOT NULL,
  day        TEXT NOT NULL,
  engagement INTEGER NOT NULL,
  PRIMARY KEY (source, source_id, day)
);
"""


ADDED_COLUMNS = [
    ("runs", "skipped", "INTEGER NOT NULL DEFAULT 0"),
    ("items", "ai_summary", "TEXT"),
    ("items", "ai_category", "TEXT"),
    ("items", "ai_rating", "INTEGER"),
    ("items", "ai_provider", "TEXT"),
    ("items", "ai_model", "TEXT"),
    ("items", "ai_at", "TEXT"),
    ("items", "ai_attempts", "INTEGER NOT NULL DEFAULT 0"),
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path = "data/intel.db") -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: Streamlit may call from a different thread than the one that opened it.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    # Columns added after the first release: add them in place to older databases.
    for table, col, decl in ADDED_COLUMNS:
        if col not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    conn.commit()
    return conn


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    if "extra" in d:
        d["extra"] = json.loads(d["extra"]) if d["extra"] else {}
    return d


def upsert_items(conn: sqlite3.Connection, items: list[dict], day: str | None = None) -> int:
    """Insert or update items, and record today's engagement in `snapshots` (`day` overrides, for tests)."""
    ts = now_iso()
    day = day or ts[:10]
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
                 collected_at = excluded.collected_at
               -- All feeds share the 'rss' id space: only the feed that created a row may change it.
               WHERE items.source != 'rss'
                  OR json_extract(items.extra, '$.feed') IS json_extract(excluded.extra, '$.feed')""",
            rows,
        )
        conn.executemany(
            """INSERT INTO snapshots (source, source_id, day, engagement) VALUES (?, ?, ?, ?)
               ON CONFLICT (source, source_id, day) DO UPDATE SET engagement = excluded.engagement""",
            [(i["source"], i["source_id"], day, i["engagement"]) for i in items if i.get("engagement") is not None],
        )
    return len(rows)


def growth(conn, since: str) -> list[dict]:
    """Per item: engagement at its first and latest snapshot on/after `since` (needs two different days)."""
    return [dict(r) for r in conn.execute(
        """WITH w AS (SELECT * FROM snapshots WHERE day >= ?),
                span AS (SELECT source, source_id, min(day) d0, max(day) d1 FROM w
                         GROUP BY source, source_id HAVING d0 < d1)
           SELECT i.id, span.source, span.source_id, a.engagement AS start, b.engagement AS "end",
                  span.d0 AS since
           FROM span
           JOIN w a ON a.source = span.source AND a.source_id = span.source_id AND a.day = span.d0
           JOIN w b ON b.source = span.source AND b.source_id = span.source_id AND b.day = span.d1
           JOIN items i ON i.source = span.source AND i.source_id = span.source_id""",
        (since,),
    )]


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


def unrated(conn, limit: int, max_attempts: int = 3) -> list[dict]:
    """Newest items without an AI rating, skipping ones that already failed `max_attempts` times."""
    return [_row(r) for r in conn.execute(
        "SELECT * FROM items WHERE ai_rating IS NULL AND ai_attempts < ? ORDER BY published_at DESC LIMIT ?",
        (max_attempts, limit))]


def add_ai_attempt(conn, ids: list[int]) -> None:
    with conn:
        conn.executemany("UPDATE items SET ai_attempts = ai_attempts + 1 WHERE id = ?", [(i,) for i in ids])


def set_ai(conn, rows: list[tuple[int, str, str, int]], provider: str, model: str) -> None:
    """rows: (id, summary, category, rating 1-10)."""
    ts = now_iso()
    with conn:
        conn.executemany(
            """UPDATE items SET ai_summary = ?, ai_category = ?, ai_rating = ?, ai_provider = ?, ai_model = ?,
                                 ai_at = ? WHERE id = ?""",
            [(s, c, r, provider, model, ts, id_) for id_, s, c, r in rows],
        )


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
