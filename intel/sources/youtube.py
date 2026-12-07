"""YouTube videos via the Data API v3. Needs YOUTUBE_API_KEY (default quota 10,000 units/day)."""

from datetime import datetime, timedelta, timezone

import httpx

from intel.sources import SourceSkipped
from intel.text import strip_html

NAME = "youtube"
API = "https://www.googleapis.com/youtube/v3"
MAX_QUERIES = 5  # search.list costs 100 units each; videos.list costs 1


def _int(v) -> int | None:
    return int(v) if v is not None else None


def normalize(search: dict, videos: dict, cfg: dict) -> list[dict]:
    stats = {v["id"]: v.get("statistics", {}) for v in videos.get("items", [])}
    out = []
    for r in search.get("items", []):
        vid = (r.get("id") or {}).get("videoId")
        if not vid:
            continue
        s, st = r["snippet"], stats.get(vid, {})
        out.append({
            "source": NAME,
            "source_id": vid,
            "title": strip_html(s["title"]) or s["title"],
            "url": f"https://www.youtube.com/watch?v={vid}",
            "author": s.get("channelTitle"),
            "description": strip_html(s.get("description")),
            "published_at": datetime.fromisoformat(s["publishedAt"]).isoformat(),
            "engagement": _int(st.get("viewCount")),
            "extra": {"channel_id": s.get("channelId"), "likes": _int(st.get("likeCount")),
                      "comments": _int(st.get("commentCount"))},
        })
    return out


def _get(client: httpx.Client, path: str, params: dict) -> dict:
    r = client.get(f"{API}/{path}", params=params)
    if r.is_error:
        # Not raise_for_status(): its message includes the URL, which contains the API key.
        raise RuntimeError(f"YouTube {path} returned HTTP {r.status_code}")
    return r.json()


def fetch(cfg: dict, env, client: httpx.Client) -> list[dict]:
    key = env.get("YOUTUBE_API_KEY")
    if not key:
        raise SourceSkipped("YOUTUBE_API_KEY not set")
    after = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items: dict[str, dict] = {}
    for query in cfg.get("youtube", {}).get("queries", [])[:MAX_QUERIES]:
        search = _get(client, "search", {"part": "snippet", "type": "video", "order": "viewCount",
                                          "maxResults": 25, "publishedAfter": after, "q": query, "key": key})
        ids = [r["id"]["videoId"] for r in search.get("items", []) if r.get("id", {}).get("videoId")]
        videos = _get(client, "videos", {"part": "statistics", "id": ",".join(ids), "key": key}) if ids else {}
        for item in normalize(search, videos, cfg):
            items[item["source_id"]] = item
    return list(items.values())
