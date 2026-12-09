# AI Radar

A dashboard that collects what is new in AI tools from GitHub, YouTube, newsletters and Reddit, then lets you filter and search it.

![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Streamlit 1.68+](https://img.shields.io/badge/Streamlit-1.68%2B-FF4B4B?logo=streamlit&logoColor=white)
![SQLite FTS5](https://img.shields.io/badge/SQLite-FTS5-003B57?logo=sqlite&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

**[Live demo](https://ai-radar-black.vercel.app)**

## Features

- Collects from GitHub, YouTube, RSS newsletters and Reddit. A source without keys, or one that fails, does not stop the others.
- Re-running collection updates items instead of duplicating them.
- Gives each item a category (keyword rules) and a quality score from 0 to 100.
- Filters by source, category and date, plus full-text search.
- Charts items and quality by source, new items per day, trending words and the fastest-growing items.
- Optional AI summaries, categories and 1–10 ratings from Gemini, Claude or any OpenAI-compatible server (including Ollama and LM Studio), with failover.
- Optional daily collection on macOS through launchd.
- A hosted, read-only copy on Vercel: visitors can add their own cloud AI key and summarize the newest items. Keys and results stay in that visit only.

There are no user accounts or admin panel. One optional password protects the whole dashboard.

## Screenshots

The data shown is public content collected from GitHub and newsletters. No YouTube or Reddit keys were set.

**Overview:** totals and new items per day.

![Dashboard overview with filters, totals and a timeline](docs/screenshots/01-dashboard-overview.png)

**Trends and sources:** rising words beside items and quality per source, then the growth panel.

![Trending topics, sources and quality, and fastest growing](docs/screenshots/02-trends-and-sources.png)

**Items:** the full list, on its own tab.

![Table of items with source, category, score and date](docs/screenshots/03-items.png)

**Search:** item counts, charts and tables follow the filters.

![Dashboard filtered by the search term mcp](docs/screenshots/04-search-filter.png)

**AI providers:** add, test, reorder and remove providers.

![AI providers dialog with the add provider form](docs/screenshots/05-ai-providers-dialog.png)

**Password screen:** shown only when `DASHBOARD_PASSWORD` is set.

![Dashboard password field](docs/screenshots/06-password-screen.png)

**Mobile**

<img src="docs/screenshots/07-mobile-overview.png" alt="Dashboard totals on a phone-sized screen" width="260"> <img src="docs/screenshots/08-mobile-footer.png" alt="Item list and footer on a phone-sized screen" width="260">

## Tech stack

| Part | Used |
| --- | --- |
| Language | Python 3.12+, managed with [uv](https://docs.astral.sh/uv/) |
| Dashboard | Streamlit (built-in ECharts), served through Starlette |
| Database | SQLite with FTS5 |
| Collection | httpx, feedparser |
| AI | `aiengine/` (this repo) and the Anthropic SDK |
| Tests | pytest |

## Project structure

```text
server.py          entry point: app.py plus security headers, author tags, /humans.txt
app.py             the dashboard
intel/
  collect.py       runs the collectors
  sources/         one module each: github, youtube, rss, reddit
  db.py            schema and queries (items, runs, snapshots)
  scoring.py       quality score
  categorize.py    keyword categories
  trends.py        rising words
  enrich.py        AI summaries and ratings
  guard.py         origin and password checks
  provider_ui.py   AI providers dialog
aiengine/          reusable multi-provider AI engine
config.toml        queries, feeds, subreddits, categories
scripts/           daily collection (macOS) and Vercel deploy
deploy/            settings for the hosted, read-only copy
.github/workflows/ daily hosted deploy (GitHub Actions)
humans.txt         creator credit, served at /humans.txt
LICENSE            MIT
tests/             tests and saved sample API responses
docs/              design notes and the AI engine guide
```

## Prerequisites

- Python 3.12 or newer
- uv
- macOS, only for `scripts/schedule.sh`

## Getting started

Clone the repository:

```bash
git clone https://github.com/Asif259/ai-radar.git
```

```bash
cd ai-radar
```

```bash
uv sync
```

Create the settings file. Every value in it is optional.

```bash
cp .env.example .env
```

Collect data. The database is created at `data/intel.db`; there are no migrations or seed steps.

```bash
uv run --env-file .env python -m intel.collect
```

Open the dashboard at http://localhost:8501:

```bash
uv run --env-file .env streamlit run server.py
```

### Environment variables

| Variable | Required | Description | Example |
| --- | --- | --- | --- |
| `GITHUB_TOKEN` | No | Raises GitHub's search rate limit | `<your token>` |
| `YOUTUBE_API_KEY` | For YouTube | Without it YouTube is skipped | `<your key>` |
| `REDDIT_CLIENT_ID` | For Reddit | Without both Reddit values, Reddit is skipped | `<client id>` |
| `REDDIT_CLIENT_SECRET` | For Reddit | See above | `<client secret>` |
| `DASHBOARD_PASSWORD` | No | Asks for this password before showing the dashboard | `<a long password>` |
| `ANTHROPIC_API_KEY` | No | Used by a Claude provider saved without a key | `<your key>` |
| `INTEL_DB` | No | Database path | `data/intel.db` |
| `INTEL_PROVIDERS` | No | AI provider settings path | `data/providers.json` |
| `INTEL_PUBLIC` | No | Set only by `scripts/deploy.sh` for the hosted copy: read-only, no Refresh, visitor-session AI | `1` |

### AI summaries

Use **AI providers** in the sidebar: add a provider, choose a model, test it, switch it on. Keys are saved in `data/providers.json` (git-ignored, readable only by you). See [the AI engine guide](docs/multi-provider-ai-engine.md).

### Configuration

Edit `config.toml` to change search queries, subreddits, feeds, categories and how many items go into one AI request. YouTube searches cost 100 of the 10,000 daily quota units each.

## Commands

| Command | What it does |
| --- | --- |
| `uv run --env-file .env python -m intel.collect` | Collect from all sources |
| `uv run --env-file .env python -m intel.collect github` | Collect one source (`rss`, `github`, `youtube`, `reddit`) |
| `uv run --env-file .env streamlit run server.py` | Start the dashboard |
| `uv run pytest` | Run the tests (no live API calls) |
| `scripts/schedule.sh install 08:00` | Collect daily; log in `data/collect.log` |
| `scripts/schedule.sh status` | Show the schedule |
| `scripts/schedule.sh remove` | Remove the schedule |

No build or lint commands are configured.

## Deployment

Live: https://ai-radar-black.vercel.app

The hosted copy never changes its data: no Refresh button and no growth history, because every deployment starts from a new database. Visitors can add their own cloud AI provider under **AI providers** and summarize the newest items. Their key is kept in server memory for that visit only, and the results are visible only to them.

`scripts/deploy.sh` collects fresh data and deploys the committed files to Vercel. Run it after `vercel login`:

```bash
scripts/deploy.sh
```

`.github/workflows/deploy.yml` runs the same script daily at 02:00 UTC. It needs the repository variables `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` and the secret `VERCEL_TOKEN`.

The full version stays on your own machine: it listens on localhost only, because it can save API keys.

## Contributing

Run `uv run pytest` before sending a change. Collectors only fetch and store; the dashboard reads. Treat all collected content as untrusted. The full rules are in [CLAUDE.md](CLAUDE.md).

## License

[MIT](LICENSE)

---

Designed & built by [Ashraful Asif](https://ashrafulasif.vercel.app)
