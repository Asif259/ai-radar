# Data Intelligence Dashboard — Design

Date: 2026-12-07
Status: approved 2026-12-07

## Intent

Track the **AI tools landscape** from one place. The tool pulls new and popular items from GitHub, YouTube, newsletters and Reddit. It stores them in one database and shows what is new, what is popular and what topics are rising. It is a learning project: multi-source collection, normalizing different API formats, schema design and a visual layer.

## Goals

- Collect from four sources: GitHub repos, YouTube videos, newsletter articles (RSS) and Reddit posts.
- Store everything in one table with category, quality score and source metadata.
- Dashboard shows: items by source, trending topics, quality breakdown and a timeline of new items.
- Filter by category, source and date. Full-text search across titles and descriptions.
- Topic, queries, feeds and categories live in one editable config file, so the topic can change without code changes.

## Non-goals (for now)

- Hosting online, user accounts or sharing.
- Automatic scheduled runs. Collection runs on demand (command or dashboard button).
- AI-based rating or summaries. These can be added later as a separate scoring step.
- Scraping websites. Only official APIs and RSS.

## Anti-goals (failure even if it works)

- One broken source stops the whole run.
- Re-running creates duplicate items.
- API keys end up in code, git or logs.
- The quality score just ranks by raw numbers, so GitHub stars always beat a good newsletter post.

## Constraints

- Runs on a Mac, local only. No cost beyond free API tiers.
- **GitHub:** no official trending API. Use the Search API. Optional `GITHUB_TOKEN` raises the rate limit.
- **YouTube:** needs `YOUTUBE_API_KEY` (free, Google Cloud). Default quota 10,000 units/day; `search.list` costs 100, `videos.list` costs 1. Keep to about 5 search queries per run.
- **Reddit:** official API needs a registered app; approval for new apps became stricter in late 2025 (not verified today). The Reddit collector is off unless `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` exist. The dashboard must work without Reddit.
- **RSS:** no keys. Feeds listed in config.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| A | Python collectors + SQLite + Streamlit, local | Fastest, free, plain look, manual refresh |
| B | Next.js on Vercel + Supabase + daily schedule | Shareable, auto-updates; much more setup and accounts, ~10h+ |
| C | **A, built so it can move to B later** | Same speed as A; collectors are reusable if hosted later |

**Picked: C.** The user is learning and wants a working result in a few hours. Keeping collectors separate from the dashboard keeps the move to hosting open without paying for it now.

## Design

### Project layout

```
config.toml              topic, queries, feeds, subreddits, category keywords, weights
.env                     keys (git-ignored); .env.example committed
app.py                   Streamlit dashboard
intel/
  db.py                  connect, create schema, upsert, query helpers
  collect.py             CLI entry: runs enabled collectors, logs to runs
  categorize.py          keyword rules -> category
  scoring.py             quality score
  trends.py              trending-topic calculation
  sources/
    github.py  youtube.py  rss.py  reddit.py
tests/
  fixtures/              saved sample API responses
  test_*.py
data/intel.db            git-ignored
```

### Shared item shape

Every collector returns a list of dicts with the same keys. That is the "normalizing" step.

```sql
CREATE TABLE items (
  id            INTEGER PRIMARY KEY,
  source        TEXT NOT NULL,          -- github | youtube | rss | reddit
  source_id     TEXT NOT NULL,          -- repo full_name, video id, entry id/link, post id
  title         TEXT NOT NULL,
  url           TEXT NOT NULL,
  author        TEXT,                   -- owner, channel, feed name, subreddit user
  description   TEXT,
  published_at  TEXT NOT NULL,          -- ISO 8601 UTC
  collected_at  TEXT NOT NULL,
  engagement    INTEGER,                -- stars | views | upvotes | NULL for RSS
  category      TEXT,
  quality_score REAL,                   -- 0-100
  extra         TEXT,                   -- JSON: forks, language, comments, likes, subreddit, feed name...
  UNIQUE (source, source_id)
);
CREATE VIRTUAL TABLE items_fts USING fts5(title, description, content='items', content_rowid='id');
-- triggers keep items_fts in sync on insert/update/delete

CREATE TABLE runs (
  id INTEGER PRIMARY KEY, source TEXT, started_at TEXT, finished_at TEXT,
  ok INTEGER, items INTEGER, error TEXT
);
```

Upsert on `(source, source_id)` updates engagement and description, so stars and views stay current.

### Collectors

- **GitHub:** Search API, one call per query in config (for example `topic:llm`, `topic:ai-agents`), filtered to repos created or pushed in the last 30 days, sorted by stars, 30 results each. Engagement = stars.
- **YouTube:** `search.list` per query (last 30 days, by view count, 25 results), then one `videos.list` call for view counts. Engagement = views.
- **RSS:** `feedparser` over the feed list. Engagement = NULL.
- **Reddit:** OAuth app-only token, `top` posts of the week per subreddit in config. Engagement = score. Skipped when keys are missing.

Each collector: fetch, normalize, return. `collect.py` handles categorize, score, upsert and the `runs` log, and wraps each source in its own try/except.

### Category

Keyword rules in `config.toml`, matched case-insensitively on title + description. First match wins, else `other`. Starting set (my call, editable): agents, coding assistants, LLM frameworks, RAG & search, local & open models, image/video/audio, evals & observability.

### Quality score (0-100)

- **Popularity (70%)**: percentile rank of engagement **within the same source** over the last 30 days. This makes 500 stars and 50,000 views comparable.
- **Freshness (30%)**: 100 for today, halving every 7 days.
- **RSS** has no engagement: popularity = a per-feed weight from config (default 60).
- Bands for the dashboard: High ≥ 70, Medium 40–69, Low < 40.
- Recomputed for all items after each run, because percentiles shift.

### Trending topics

Words and two-word phrases from titles. Compare counts in the last 7 days against the 7 days before, ignoring a stopword list. Show the top 15 by rise, with counts. Simple, explainable, no AI.

### Dashboard (one page)

```
┌ Sidebar ───────────┐ ┌ KPI row: total items · new this week · sources ok · last run ┐
│ Search [_______]   │ ├ Items by source (bar) ──────┬ Quality bands by source (stacked) ┤
│ Source  [x][x][x]  │ ├ Timeline: new items/day by source (line, 30 days) ──────────────┤
│ Category [multi]   │ ├ Trending topics (bar, top 15 rising) ───────────────────────────┤
│ Date range         │ ├ Results table: title(link) · source · category · score · date ──┤
│ [Refresh data]     │ └─────────────────────────────────────────────────────────────────┘
└────────────────────┘
```

All panels follow the sidebar filters. Search uses FTS5. "Refresh data" runs the same code as the CLI and shows per-source results. Streamlit built-in charts only.

### Testing

- Normalizer tests per source against saved JSON/XML fixtures.
- Scoring tests: percentile within source, freshness decay, RSS weight.
- DB tests: upsert has no duplicates, FTS finds updated text.
- No live API calls in tests.

### Build order

1. DB + schema + RSS collector + bare dashboard table (end-to-end on one source, no keys needed).
2. GitHub collector.
3. Categorize + scoring + charts + filters + search.
4. YouTube collector.
5. Trending topics.
6. Reddit collector (only if keys are available).

## Decided by the user

- Option C, local first.
- Topic: AI tools.

## My calls (correct any)

- `uv` for Python, Streamlit built-in charts, no plotting library.
- Free formula-based quality score, no AI rating.
- Starting categories, queries and feeds as above; all editable in `config.toml`.
- Reddit off by default until keys exist.
- 30-day collection window.

## Left to the builder

- Exact queries and starting feed list (seed with a few well-known AI newsletters/blogs; user will edit).
- Stopword list, chart styling, table page size.
- Git: the folder is not a repo yet; initialise one before step 1.
