"""GitHub repos via the Search API (GitHub has no official 'trending' API)."""

from datetime import date, datetime, timedelta

import httpx

from intel.text import strip_html

NAME = "github"
URL = "https://api.github.com/search/repositories"


def normalize(raw: dict, cfg: dict) -> list[dict]:
    return [
        {
            "source": NAME,
            "source_id": r["full_name"],
            "title": r["full_name"],
            "url": r["html_url"],
            "author": (r.get("owner") or {}).get("login"),
            "description": strip_html(r.get("description")),
            "published_at": datetime.fromisoformat(r["created_at"]).isoformat(),
            "engagement": r.get("stargazers_count"),
            "extra": {
                "forks": r.get("forks_count"),
                "language": r.get("language"),
                "topics": r.get("topics") or [],
                "pushed_at": r.get("pushed_at"),
            },
        }
        for r in raw.get("items", [])
    ]


def fetch(cfg: dict, env, client: httpx.Client) -> list[dict]:
    # created (not pushed) in the window: published_at is created_at, and older items are dropped anyway.
    since = (date.today() - timedelta(days=30)).isoformat()
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if env.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {env['GITHUB_TOKEN']}"
    items: dict[str, dict] = {}
    queries = cfg.get("github", {}).get("queries", [])
    errors = []
    for query in queries:
        try:
            r = client.get(URL, headers=headers, params={
                "q": f"{query} created:>={since}", "sort": "stars", "order": "desc", "per_page": 30,
            })
            r.raise_for_status()
        except httpx.HTTPError as exc:  # e.g. 429 rate limit on one query: keep the rest
            errors.append(exc)
            continue
        for item in normalize(r.json(), cfg):
            items[item["source_id"]] = item
    if queries and len(errors) == len(queries):
        raise errors[0]
    return list(items.values())
