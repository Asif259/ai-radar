"""Reddit top posts via the official OAuth API. Opt-in: needs REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET.

Check Reddit's current Data API terms before the first live run; access for new apps needs approval.
"""

from datetime import datetime, timezone

import httpx

from intel.sources import SourceSkipped
from intel.text import strip_html

NAME = "reddit"
USER_AGENT = "script:intel-dashboard:0.1 (personal research dashboard)"


def normalize(listing: dict, cfg: dict) -> list[dict]:
    out = []
    for child in listing.get("data", {}).get("children", []):
        d = child.get("data", {})
        if not d.get("id"):
            continue
        out.append({
            "source": NAME,
            "source_id": d["id"],
            "title": strip_html(d.get("title")) or d.get("title", ""),
            "url": "https://www.reddit.com" + d["permalink"],
            "author": d.get("author"),
            "description": strip_html(d.get("selftext")),
            "published_at": datetime.fromtimestamp(d["created_utc"], timezone.utc).isoformat(),
            "engagement": d.get("score"),
            "extra": {"subreddit": d.get("subreddit"), "num_comments": d.get("num_comments"),
                      "link_url": d.get("url")},
        })
    return out


def fetch(cfg: dict, env, client: httpx.Client) -> list[dict]:
    cid, secret = env.get("REDDIT_CLIENT_ID"), env.get("REDDIT_CLIENT_SECRET")
    if not (cid and secret):
        raise SourceSkipped("REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET not set")
    headers = {"User-Agent": USER_AGENT}
    tok = client.post("https://www.reddit.com/api/v1/access_token", auth=(cid, secret),
                      data={"grant_type": "client_credentials"}, headers=headers)
    tok.raise_for_status()
    headers["Authorization"] = f"Bearer {tok.json()['access_token']}"
    items: dict[str, dict] = {}
    subs = cfg.get("reddit", {}).get("subreddits", [])
    errors = []
    for sub in subs:
        try:
            r = client.get(f"https://oauth.reddit.com/r/{sub}/top", params={"t": "week", "limit": 25},
                           headers=headers)
            r.raise_for_status()
        except httpx.HTTPError as exc:  # private/banned subreddit or rate limit: keep the rest
            errors.append(exc)
            continue
        for item in normalize(r.json(), cfg):
            items[item["source_id"]] = item
    if subs and len(errors) == len(subs):
        raise errors[0]
    return list(items.values())
