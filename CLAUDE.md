# Data Intelligence Dashboard

Local tool that collects items about the **AI tools landscape** from GitHub, YouTube, newsletters (RSS) and Reddit. It stores them in one SQLite database and shows them in a Streamlit dashboard with filters and full-text search.

Design: `docs/superpowers/specs/2026-12-07-data-intelligence-dashboard-design.md`. Read it before changing structure.

## Stack

- Python 3.12+, managed with `uv`.
- SQLite (stdlib `sqlite3`) with FTS5 for search. One file: `data/intel.db` (git-ignored).
- Collectors: `httpx` for APIs, `feedparser` for RSS.
- Dashboard: Streamlit with its built-in charts. Use the `developing-with-streamlit` skill for any Streamlit work.
- Config: `config.toml`, read with stdlib `tomllib`. Holds the topic, queries, subreddits, feeds and category keywords.
- Secrets: `.env` (git-ignored), loaded with `uv run --env-file .env`. Never commit keys and never print them.

## Commands

```bash
uv run --env-file .env python -m intel.collect          # run all enabled collectors
uv run --env-file .env python -m intel.collect github   # run one source
uv run streamlit run app.py                             # open dashboard
uv run pytest                                           # tests
scripts/schedule.sh install 08:00 | remove | status     # daily collection via launchd; log in data/collect.log
```

## Rules

- Collectors stay separate from the dashboard. A collector only fetches, normalizes to the shared item shape, and upserts. The dashboard only reads.
- Every source maps into the one `items` table. Source-specific fields go in the `extra` JSON column, not new columns.
- Upsert on `(source, source_id)`. Re-running a collector must never create duplicates.
- A source with missing keys or a failed request is skipped and logged in `runs`. It must not stop the other sources.
- Quality score and category are computed in `intel/scoring.py` and `intel/categorize.py`, never inside a collector.
- Test normalizers against saved sample API responses in `tests/fixtures/`. Tests never call live APIs.
- Respect API quotas: YouTube search costs 100 units of a 10,000/day default. Keep query counts in `config.toml` small.
