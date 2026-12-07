"""Newsletters and blogs via RSS/Atom feeds listed in config.toml."""

import calendar
import io
import logging
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import feedparser
import httpx

from intel.text import no_control_chars, plain_text, strip_html

NAME = "rss"
# Limits on what one feed host can make us hold or store.
MAX_BYTES = 5_000_000
DEADLINE_S = 60  # whole download; httpx's own timeout only covers each read
MAX_ENTRIES, MAX_TITLE, MAX_DESCRIPTION = 200, 300, 5000
log = logging.getLogger(__name__)


def _date(entry) -> str:
    # Fallback order: published -> updated -> now. feedparser gives UTC struct_time.
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    now = datetime.now(timezone.utc)
    # A future date would pin the item to the top of every list and queue: clamp to now.
    dt = min(datetime.fromtimestamp(calendar.timegm(st), timezone.utc), now) if st else now
    return dt.isoformat(timespec="seconds")


def _web_url(url: str) -> str:
    """Only http(s) may become a clickable link: javascript:, data:, file: are dropped."""
    try:
        return url if urlsplit(url).scheme in ("http", "https") else ""
    except ValueError:
        return ""


def _download(client: httpx.Client, url: str) -> bytes:
    started, body = time.monotonic(), bytearray()
    with client.stream("GET", url, follow_redirects=True) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise ValueError("feed too large")
            if time.monotonic() - started > DEADLINE_S:
                raise ValueError("feed too slow")
    return bytes(body)


def normalize(parsed, cfg: dict, feed: dict) -> list[dict]:
    out, seen = [], set()
    for e in parsed.entries[:MAX_ENTRIES]:
        sid = e.get("id") or e.get("link")
        if not sid or not e.get("title") or sid in seen:
            continue
        seen.add(sid)
        out.append({
            "source": NAME,
            "source_id": sid,
            "title": (plain_text(e.get("title")) or e.get("title"))[:MAX_TITLE],
            "url": _web_url(e.get("link") or sid),
            "author": e.get("author") or feed["name"],
            "description": (strip_html(e.get("summary")) or "")[:MAX_DESCRIPTION] or None,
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
            # BytesIO: given raw bytes, feedparser would open() a body that names a local file.
            items += normalize(feedparser.parse(io.BytesIO(_download(client, feed["url"]))), cfg, feed)
        except Exception as exc:  # one bad feed must not drop the others
            reason = no_control_chars(str(exc))
            log.warning("feed %s failed: %s", feed.get("name"), reason)
            failed.append(f"{feed.get('name')}: {reason}")
    if feeds and len(failed) == len(feeds):  # all failed: report it, don't show "0 items, ok"
        raise RuntimeError(f"{len(failed)} of {len(feeds)} feeds failed; first: {failed[0]}")
    return items
