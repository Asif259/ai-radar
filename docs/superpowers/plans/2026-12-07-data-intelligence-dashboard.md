# Data Intelligence Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local tool that collects AI-tools items from RSS, GitHub, YouTube and Reddit into one SQLite database and shows them in a filterable, searchable Streamlit dashboard.

**Architecture:** Each source module fetches and normalizes to one shared item dict. `intel/collect.py` runs sources in isolation, upserts, then recomputes category and quality for all items. `app.py` only reads the DB.

**Tech Stack:** Python 3.12+, uv, sqlite3 + FTS5, httpx, feedparser, Streamlit (built-in charts), pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-data-intelligence-dashboard-design.md`

## Global Constraints

- Python 3.12+; config read with stdlib `tomllib`; no plotting library beyond Streamlit built-ins.
- Runtime deps only: `httpx`, `feedparser`, `streamlit`. Dev: `pytest`.
- Keys from env only: `GITHUB_TOKEN` (optional), `YOUTUBE_API_KEY`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`. Never logged, never committed. `.env` and `data/` git-ignored.
- Upsert key `(source, source_id)`; re-runs never duplicate.
- One failing or skipped source never stops the others; each is logged in `runs`.
- Collection window: 30 days. YouTube: ≤ 5 search queries per run.
- Quality = 0.7 × popularity + 0.3 × freshness. Popularity = percentile of engagement within same source over last 30 days. Freshness = `100 * 0.5 ** (age_days / 7)`. RSS popularity = per-feed weight, default 60. Bands: High ≥ 70, Medium 40–69, Low < 40.
- Category: first keyword-rule match on title + description, case-insensitive, else `other`.
- Trending: top 15 words/two-word phrases by (last 7 days count − prior 7 days count), stopwords removed.
- Tests never call live APIs; fixtures in `tests/fixtures/`.
- Use the `developing-with-streamlit` skill for all Streamlit work.

## Review Focus

1. **Entry with missing or odd date** (RSS item with no `published`, only `updated`, or neither) → fall back `published` → `updated` → collection time; never crash. Test in Task 2.
2. **Search text with FTS syntax characters** (`"AI/ML"`, `c++`, `-agent`, a lone `"`) → returns results or nothing, never an error. Test in Task 1.
3. **First launch with an empty database** → dashboard renders an empty state, no exception. Test in Task 5.
4. **HTTP 403/429 or timeout from one source** → that source logged `ok=0` with error text, others still run. Test in Task 2.
5. **HTML in descriptions** (RSS summaries, Reddit selftext) → stored as plain text so search and table stay readable. Test in Task 2.

---

## Shared shapes (used by every task)

**Item dict** returned by every `normalize`:
`{"source": str, "source_id": str, "title": str, "url": str, "author": str | None, "description": str | None, "published_at": str (ISO 8601 UTC), "engagement": int | None, "extra": dict}`

**Source module contract** (`intel/sources/<name>.py`):
- `NAME: str` — `"rss" | "github" | "youtube" | "reddit"`
- `normalize(raw, cfg: dict) -> list[dict]` — pure; tested with fixtures.
- `fetch(cfg: dict, env: Mapping[str, str], client: httpx.Client) -> list[dict]` — calls API, returns `normalize(...)`. Raises `intel.sources.SourceSkipped(reason)` when a required key is missing.

---

### Task 1: Project scaffold + database

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `config.toml`, `intel/__init__.py`, `intel/config.py`, `intel/db.py`, `intel/sources/__init__.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces:
  - `intel.config.load(path: str | Path = "config.toml") -> dict`
  - `intel.sources.SourceSkipped(Exception)`
  - `intel.db.connect(path: str | Path = "data/intel.db") -> sqlite3.Connection` — creates parent dir and schema (spec tables `items`, `items_fts`, `runs`, plus FTS sync triggers); `row_factory = sqlite3.Row`.
  - `intel.db.upsert_items(conn, items: list[dict]) -> int` — sets `collected_at` to now UTC; `extra` stored as JSON; on conflict updates title, description, engagement, extra, collected_at. Returns count.
  - `intel.db.log_run(conn, source: str, started_at: str, finished_at: str, ok: bool, items: int, error: str | None) -> None`
  - `intel.db.all_items(conn) -> list[dict]` — every row, `extra` decoded.
  - `intel.db.set_derived(conn, rows: list[tuple[int, str, float]]) -> None` — `(id, category, quality_score)`.
  - `intel.db.query_items(conn, *, sources: list[str] | None = None, categories: list[str] | None = None, since: str | None = None, until: str | None = None, search: str | None = None, limit: int = 1000) -> list[dict]` — ordered by `published_at` desc.
  - `intel.db.last_runs(conn) -> list[dict]` — latest run per source.

- [ ] **Step 1: Init repo and project**

Run: `git init && uv init --package --name intel --python 3.12 . ; uv add httpx feedparser streamlit && uv add --dev pytest`
Then adjust layout so the package is `intel/` at repo root (not `src/`). `.gitignore`: `.env`, `data/`, `.venv/`, `__pycache__/`. `.env.example` lists the four key names, empty. `config.toml` sections: `[topic]`, `[github] queries`, `[youtube] queries` (5), `[reddit] subreddits`, `[[rss.feeds]] name/url/weight` (seed 4–6 well-known AI newsletters/blogs), `[categories]` mapping each of the 7 spec categories to keyword lists, `[trends] stopwords`.

- [ ] **Step 2: Write failing tests** in `tests/test_db.py` using `connect(tmp_path / "t.db")`:
  - `test_upsert_twice_no_duplicates`: upsert same item twice with engagement 10 then 20 → one row, engagement 20.
  - `test_fts_finds_updated_description`: upsert, re-upsert with description `"vector database"` → `query_items(search="vector")` returns it.
  - `test_search_special_chars_do_not_raise`: for `'"AI/ML"'`, `"c++"`, `"-agent"`, `'"'` → `query_items(search=s)` returns a list.
  - `test_filters`: two items different source/date → `sources=["rss"]` and `since=` each narrow correctly.
  - `test_log_run_and_last_runs`: two runs for `rss` → `last_runs` returns the later one.

- [ ] **Step 3: Run** `uv run pytest tests/test_db.py -v` → FAIL (module missing).

- [ ] **Step 4: Implement** `intel/config.py`, `intel/sources/__init__.py`, `intel/db.py`. Search safety: split input on whitespace, strip `"` from each token, wrap each as `"token"` and join with spaces before `MATCH`; empty after cleaning → ignore search.

- [ ] **Step 5: Run** `uv run pytest -v` → PASS.

- [ ] **Step 6: Commit** `git add -A && git commit -m "feat: scaffold project and sqlite store with fts search"` (with attribution trailer).

---

### Task 2: RSS collector + collect runner + bare dashboard

**Files:**
- Create: `intel/sources/rss.py`, `intel/text.py`, `intel/collect.py`, `app.py`, `tests/fixtures/rss_sample.xml`
- Test: `tests/test_rss.py`, `tests/test_collect.py`

**Interfaces:**
- Consumes: Task 1 db + config.
- Produces:
  - `intel.text.strip_html(s: str | None) -> str | None` — tags removed, entities unescaped, whitespace collapsed.
  - `intel.sources.rss.normalize(parsed, cfg: dict, feed: dict) -> list[dict]` — `parsed` is a `feedparser` result; `feed` is one `[[rss.feeds]]` entry. `source_id` = entry `id` else `link`; `engagement` None; `extra = {"feed": feed["name"], "weight": feed.get("weight", 60)}`.
  - `intel.sources.rss.fetch(cfg, env, client) -> list[dict]` — fetch each feed URL with `client`, parse bytes with `feedparser.parse`; one bad feed is skipped, not fatal.
  - `intel.collect.SOURCES: dict[str, module]` — registry; later tasks add entries.
  - `intel.collect.run(conn, cfg: dict, env: Mapping[str, str], names: list[str] | None = None, client: httpx.Client | None = None) -> dict[str, dict]` — per source `{"ok": bool, "items": int, "error": str | None, "skipped": bool}`; each source in its own try/except; logs to `runs`; drops items older than 30 days; calls `recompute(conn, cfg)` at end (no-op stub until Task 4).
  - CLI: `python -m intel.collect [name ...]` prints one line per source.

- [ ] **Step 1: Write fixture** `tests/fixtures/rss_sample.xml`: 3 items — one normal with HTML in `<description>`, one with only `<updated>` (Atom-style) or no pubDate, one duplicate `<guid>` of the first.

- [ ] **Step 2: Write failing tests**
  - `test_rss_normalize_fields`: titles, urls, `source == "rss"`, `extra["feed"]` set.
  - `test_rss_html_stripped`: description has no `<` and entities decoded.
  - `test_rss_missing_date_falls_back`: item without pubDate gets a valid ISO `published_at`.
  - `test_collect_one_source_fails_others_run` (`test_collect.py`): monkeypatch `SOURCES` with a fake raising `httpx.HTTPStatusError` (429) and a fake returning one item → result shows first `ok=False` with error, second `ok=True, items=1`; `runs` has 2 rows.
  - `test_collect_skipped_source`: fake raising `SourceSkipped("no key")` → `skipped=True`, other sources unaffected.

- [ ] **Step 3: Run** `uv run pytest -v` → new tests FAIL.

- [ ] **Step 4: Implement** `intel/text.py` (stdlib `html.parser` + `html.unescape`), `rss.py`, `collect.py`. Dates: `published_parsed` → `updated_parsed` → now, converted to UTC ISO. httpx client: timeout 20s, a generic User-Agent `intel-dashboard/0.1`.

- [ ] **Step 5: Bare `app.py`**: connect, `st.dataframe` of `query_items()` (title, source, published_at, url as `LinkColumn`). Use the `developing-with-streamlit` skill.

- [ ] **Step 6: Verify** `uv run pytest -v` → PASS. Then `uv run python -m intel.collect rss` prints `rss: ok N items` with N > 0, and `uv run streamlit run app.py` shows rows.

- [ ] **Step 7: Commit** `feat: rss collector, isolated collect runner, bare dashboard`.

---

### Task 3: GitHub collector

**Files:**
- Create: `intel/sources/github.py`, `tests/fixtures/github_search.json`
- Modify: `intel/collect.py` (register)
- Test: `tests/test_github.py`

**Interfaces:**
- Produces: `normalize(raw: dict, cfg) -> list[dict]` over a Search API response; `source_id = full_name`, `url = html_url`, `author = owner.login`, `published_at = created_at`, `engagement = stargazers_count`, `extra = {"forks", "language", "topics", "pushed_at"}`.
- `fetch`: per query in `cfg["github"]["queries"]`, `GET https://api.github.com/search/repositories` with `q="<query> pushed:>=<today-30d>"`, `sort=stars`, `order=desc`, `per_page=30`; header `Authorization: Bearer $GITHUB_TOKEN` only when set; `Accept: application/vnd.github+json`. Token optional — never raises `SourceSkipped`.

- [ ] **Step 1: Fixture** with 2 repos (one with `description: null`, `language: null`).
- [ ] **Step 2: Failing tests** `test_github_normalize_fields`, `test_github_null_description_ok`, `test_github_no_token_no_auth_header` (fetch with `httpx.MockTransport` asserts header absent and query contains `pushed:>=`).
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement + register. Step 5: Run** → PASS; live `uv run --env-file .env python -m intel.collect github` → items > 0.
- [ ] **Step 6: Commit** `feat: github search collector`.

---

### Task 4: Categorize + quality scoring

**Files:**
- Create: `intel/categorize.py`, `intel/scoring.py`
- Modify: `intel/collect.py` (`recompute`)
- Test: `tests/test_categorize.py`, `tests/test_scoring.py`

**Interfaces:**
- Produces:
  - `categorize(text: str, rules: dict[str, list[str]]) -> str` — rules in config order; first category with any keyword as a case-insensitive substring wins; else `"other"`.
  - `percentile(value: int, peers: list[int]) -> float` — `100 * count(p <= value) / len(peers)`; empty peers → 100.
  - `freshness(published_at: str, now: datetime) -> float` — `100 * 0.5 ** (age_days / 7)`, age clamped ≥ 0.
  - `quality(popularity: float, fresh: float) -> float` — `0.7*pop + 0.3*fresh`, rounded to 1 decimal.
  - `band(score: float) -> str` — `"High"` ≥ 70, `"Medium"` ≥ 40, else `"Low"`.
  - `score_all(items: list[dict], now: datetime) -> dict[int, float]` — peers = same source, published within 30 days of `now`, non-null engagement; RSS (null engagement) uses `extra["weight"]` default 60.
  - `intel.collect.recompute(conn, cfg) -> None` — `all_items` → categorize + score_all → `set_derived`.

- [ ] **Step 1: Failing tests**
  - `test_categorize_first_match_wins`, `test_categorize_case_insensitive`, `test_categorize_other`.
  - `test_percentile_within_source`: github stars `[10, 500, 5000]` and youtube views `[100, 50000]` → top github and top youtube both 100.
  - `test_freshness_halves_weekly`: age 0 → 100, 7 days → 50, 14 days → 25 (±0.01); future date → 100.
  - `test_rss_uses_feed_weight`: rss item age 0, weight 60 → `0.7*60 + 30 = 72.0`.
  - `test_band_edges`: 70 → High, 69.9 → Medium, 40 → Medium, 39.9 → Low.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement. Step 4: Run** → PASS; run `python -m intel.collect` and check `SELECT category, count(*) FROM items GROUP BY 1` has more than just `other`.
- [ ] **Step 5: Commit** `feat: keyword categories and per-source quality score`.

---

### Task 5: Full dashboard

**Files:**
- Modify: `app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `query_items`, `last_runs`, `scoring.band`, `collect.run`.
- Layout exactly as the spec sketch: sidebar (search, source multiselect, category multiselect, date range default last 30 days, "Refresh data" button), KPI row (total items, new this week, sources ok / total from `last_runs`, last run time), items by source (bar), quality bands by source (stacked bar), new items per day by source (line, 30 days), results table (title as link, source, category, score, date). Trending panel is a placeholder until Task 7. Refresh calls `collect.run` with `os.environ` and shows per-source results with `st.status`. Cache reads with `st.cache_data(ttl=60)`, cleared after refresh. Use pandas (bundled with Streamlit) for grouping.

- [ ] **Step 1: Failing tests** with `streamlit.testing.v1.AppTest`, DB path via env var `INTEL_DB` (add to `app.py`: `os.environ.get("INTEL_DB", "data/intel.db")`):
  - `test_app_empty_db_renders`: fresh empty DB → `not at.exception`, an info message shown.
  - `test_app_with_items_renders_table`: seed 3 items → no exception, dataframe has 3 rows.
  - `test_app_search_filters`: set search input to a title word → dataframe rows reduced.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (use `developing-with-streamlit` skill). **Step 4: Run** → PASS; manual check in browser that every panel follows the filters.
- [ ] **Step 5: Commit** `feat: dashboard with filters, search, charts and refresh`.

---

### Task 6: YouTube collector

**Files:**
- Create: `intel/sources/youtube.py`, `tests/fixtures/youtube_search.json`, `tests/fixtures/youtube_videos.json`
- Modify: `intel/collect.py` (register)
- Test: `tests/test_youtube.py`

**Interfaces:**
- Produces: `normalize(search: dict, videos: dict, cfg) -> list[dict]`; `source_id = videoId`, `url = https://www.youtube.com/watch?v=<id>`, `author = channelTitle`, `published_at = publishedAt`, `engagement = int(statistics.viewCount)` (missing → None), `extra = {"channel_id", "likes", "comments"}`.
- `fetch`: raises `SourceSkipped("YOUTUBE_API_KEY not set")` if missing. Per query (first 5 only): `GET https://www.googleapis.com/youtube/v3/search` `part=snippet, type=video, order=viewCount, maxResults=25, publishedAfter=<now-30d RFC3339>, q=<query>`; then one `videos?part=statistics&id=<comma ids>` call per query. Never log the request URL (it contains the key).

- [ ] **Step 1: Fixtures** (2 videos; one without `likeCount`). **Step 2: Failing tests** `test_youtube_normalize_joins_stats`, `test_youtube_missing_stats_ok`, `test_youtube_skips_without_key`, `test_youtube_caps_queries_at_5` (MockTransport counts search calls with 7 queries → 5).
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement + register. Step 5: Run** → PASS; live run with key → items > 0.
- [ ] **Step 6: Commit** `feat: youtube collector with quota cap`.

---

### Task 7: Trending topics

**Files:**
- Create: `intel/trends.py`
- Modify: `app.py` (replace placeholder with bar chart of top 15 + counts table)
- Test: `tests/test_trends.py`

**Interfaces:**
- Produces: `rising_terms(recent: list[str], prior: list[str], stopwords: set[str], top: int = 15) -> list[tuple[str, int, int]]` — `(term, recent_count, prior_count)`. Tokenize lowercase on `[a-z0-9+#.-]+`, drop stopwords and tokens < 3 chars, count unigrams and adjacent bigrams (bigram only if neither word is a stopword), each counted once per title. Keep terms with `recent_count ≥ 2`; sort by `recent − prior` desc, then `recent` desc, then term.
- App passes titles from the current filter set split by `published_at` into last 7 days / prior 7 days.

- [ ] **Step 1: Failing tests** `test_rising_term_ranks_first` (`"mcp"` in 3 recent, 0 prior beats `"llm"` 3 recent, 3 prior), `test_bigrams_counted` (`"code review"`), `test_stopwords_removed`, `test_once_per_title` (`"agent agent agent"` counts 1).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement + wire into app. Step 4: Run** → PASS (incl. `test_app.py`).
- [ ] **Step 5: Commit** `feat: trending topics panel`.

---

### Task 8: Reddit collector (only if user has API access)

**Files:**
- Create: `intel/sources/reddit.py`, `tests/fixtures/reddit_top.json`
- Modify: `intel/collect.py` (register)
- Test: `tests/test_reddit.py`

**Interfaces:**
- Produces: `normalize(listing: dict, cfg) -> list[dict]`; `source_id = data.id`, `url = "https://www.reddit.com" + permalink`, `author = data.author`, `published_at` from `created_utc`, `engagement = data.score`, `description = strip_html(selftext)` (empty → None), `extra = {"subreddit", "num_comments", "link_url": data.url}`.
- `fetch`: raises `SourceSkipped` unless both `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` set. Token via `POST https://www.reddit.com/api/v1/access_token` (`grant_type=client_credentials`, basic auth); then `GET https://oauth.reddit.com/r/<sub>/top?t=week&limit=25` per subreddit with `Authorization: Bearer` and a descriptive User-Agent. Verify current Reddit API terms before first live run.

- [ ] **Step 1: Fixture** (2 posts; one link post with empty selftext). **Step 2: Failing tests** `test_reddit_normalize_fields`, `test_reddit_empty_selftext_none`, `test_reddit_skips_without_keys`.
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement + register. Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `feat: reddit collector (opt-in)`.
