# AI Radar

Local tool that collects items about the **AI tools landscape** from GitHub, YouTube, newsletters (RSS) and Reddit. It stores them in one SQLite database and shows them in a Streamlit dashboard with filters and full-text search.

Design: `docs/superpowers/specs/2026-12-07-data-intelligence-dashboard-design.md`. Read it before changing structure.

## Stack

- Python 3.12+, managed with `uv`.
- SQLite (stdlib `sqlite3`) with FTS5 for search. One file: `data/intel.db` (git-ignored).
- Collectors: `httpx` for APIs, `feedparser` for RSS.
- Dashboard: Streamlit with its built-in charts. Use the `developing-with-streamlit` skill for any Streamlit work.
- Config: `config.toml`, read with stdlib `tomllib`. Holds the topic, queries, subreddits, feeds and category keywords.
- Secrets, two stores, both git-ignored: `.env` for collector keys (loaded with `uv run --env-file .env`), and `data/providers.json` (0600) for AI provider keys, managed in the dashboard's "AI providers" dialog. Never commit, print or render keys; UI code reads `ProviderStore.public()` only.
- AI: `aiengine/` is a portable multi-provider engine (Gemini, Claude, OpenAI-compatible incl. Ollama/LM Studio) with failover. It must not import `intel`. Docs: `docs/multi-provider-ai-engine.md`. `intel/enrich.py` uses it to summarize, categorize and rate items.
- The dashboard binds to localhost (`.streamlit/config.toml`) because it can save keys. Keep it that way (the hosted Vercel copy is the one exception: read-only via `INTEL_PUBLIC`, built by `scripts/deploy.sh`; never add shared writes, never save visitor keys or AI results (session memory only), and never accept a visitor-typed server URL), along with `allowedHosts`, `disableDataExport`, the origin check in `intel/guard.py` and the headers in `server.py`.
- Remote input is untrusted: size/time-cap every download, never pass raw bytes to `feedparser.parse`, keep only http(s) links, strip control characters before logging. `tests/test_security.py` guards these.

## Commands

```bash
uv run --env-file .env python -m intel.collect          # run all enabled collectors
uv run --env-file .env python -m intel.collect github   # run one source
uv run --env-file .env streamlit run server.py          # open dashboard (server.py adds anti-framing headers)
uv run pytest                                           # tests
scripts/schedule.sh install 08:00 | remove | status     # daily collection via launchd; log in data/collect.log
```

## Rules

- End the page with `stop()`, never bare `st.stop()`, so the creator footer always renders.
- Collectors stay separate from the dashboard. A collector only fetches, normalizes to the shared item shape, and upserts. The dashboard only reads.
- Every source maps into the one `items` table. Source-specific fields go in the `extra` JSON column, not new columns.
- Upsert on `(source, source_id)`. Re-running a collector must never create duplicates.
- A source with missing keys or a failed request is skipped and logged in `runs`. It must not stop the other sources.
- Quality score and category are computed in `intel/scoring.py` and `intel/categorize.py`, never inside a collector. An AI category, when present, wins over keyword rules; an AI rating blends into the score (0.5 popularity, 0.2 freshness, 0.3 rating).
- Test normalizers against saved sample API responses in `tests/fixtures/`. Tests never call live APIs.
- Respect API quotas: YouTube search costs 100 units of a 10,000/day default. Keep query counts in `config.toml` small.
