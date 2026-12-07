"""Newsletters and blogs via RSS/Atom feeds listed in config.toml."""

import calendar
import logging
from datetime import datetime, timezone

import feedparser
import httpx

from intel.text import plain_text, strip_html

NAME = "rss"
log = logging.getLogger(__name__)


def _date(entry) -> str:
    # Fallback order: published -> updated -> now. feedparser gives UTC struct_time.
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    dt = datetime.fromtimestamp(calendar.timegm(st), timezone.utc) if st else datetime.now(timezone.utc)
    return dt.isoformat(timespec="seconds")


def normalize(parsed, cfg: dict, feed: dict) -> list[dict]:
    out, seen = [], set()
    for e in parsed.entries:
        sid = e.get("id") or e.get("link")
        if not sid or not e.get("title") or sid in seen:
            continue
        seen.add(sid)
        out.append({
            "source": NAME,
            "source_id": sid,
            "title": plain_text(e.get("title")) or e.get("title"),
            "url": e.get("link") or sid,
            "author": e.get("author") or feed["name"],
            "description": strip_html(e.get("summary")),
            "published_at": _date(e),
            "engagement": None,
            "extra": {"feed": feed["name"], "weight": feed.get("weight", 60)},
        })
    return out


def fetch(cfg: dict, env, client: httpx.Client) -> list[dict]:
    items, failed = [], []
    feeds = cfg.get("rss", {}).get("feeds", [])
    for feed in feeds:
        try:
            r = client.get(feed["url"], follow_redirects=True)
            r.raise_for_status()
            items += normalize(feedparser.parse(r.content), cfg, feed)
        except Exception as exc:  # one bad feed must not drop the others
            log.warning("feed %s failed: %s", feed.get("name"), exc)
            failed.append(f"{feed.get('name')}: {exc}")
    if feeds and len(failed) == len(feeds):  # all failed: report it, don't show "0 items, ok"
        raise RuntimeError(f"{len(failed)} of {len(feeds)} feeds failed; first: {failed[0]}")
    return items
