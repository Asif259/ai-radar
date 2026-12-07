import json
from pathlib import Path

import httpx
import pytest

from intel.sources import SourceSkipped, youtube

FIX = Path(__file__).parent / "fixtures"
SEARCH = json.loads((FIX / "youtube_search.json").read_text())
VIDEOS = json.loads((FIX / "youtube_videos.json").read_text())


def test_youtube_normalize_joins_stats():
    first = youtube.normalize(SEARCH, VIDEOS, {})[0]
    assert first == {
        "source": "youtube",
        "source_id": "vid1",
        "title": "Claude Code & MCP in 10 minutes",
        "url": "https://www.youtube.com/watch?v=vid1",
        "author": "AI Explained",
        "description": "Set up agents fast",
        "published_at": "2026-11-28T15:00:00+00:00",
        "engagement": 152000,
        "extra": {"channel_id": "chan1", "likes": 4100, "comments": 230},
    }


def test_youtube_missing_stats_ok():
    second = youtube.normalize(SEARCH, VIDEOS, {})[1]
    assert second["engagement"] == 830
    assert second["extra"]["likes"] is None and second["extra"]["comments"] is None
    assert second["description"] is None
    no_stats = youtube.normalize(SEARCH, {"items": []}, {})
    assert [i["engagement"] for i in no_stats] == [None, None]


def test_youtube_skips_without_key():
    with pytest.raises(SourceSkipped):
        youtube.fetch({"youtube": {"queries": ["x"]}}, {}, httpx.Client())


def test_youtube_caps_queries_at_5():
    calls = {"search": 0, "videos": 0}

    def handler(req):
        kind = req.url.path.rsplit("/", 1)[-1]
        calls[kind] += 1
        return httpx.Response(200, json=SEARCH if kind == "search" else VIDEOS)

    cfg = {"youtube": {"queries": [f"q{n}" for n in range(7)]}}
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = youtube.fetch(cfg, {"YOUTUBE_API_KEY": "k"}, client)
    assert calls == {"search": 5, "videos": 5}
    assert len(got) == 2  # same videos across queries de-duplicated


def test_youtube_error_does_not_leak_key():
    def handler(req):
        return httpx.Response(403, json={"error": {"message": "quota"}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(Exception) as exc:
            youtube.fetch({"youtube": {"queries": ["x"]}}, {"YOUTUBE_API_KEY": "SECRET123"}, client)
    assert "SECRET123" not in str(exc.value)
    assert "403" in str(exc.value)


def test_youtube_title_keeps_angle_brackets():
    s = json.loads(json.dumps(SEARCH))
    s["items"][0]["snippet"]["title"] = "C++ &lt;vector&gt; explained"
    assert youtube.normalize(s, VIDEOS, {})[0]["title"] == "C++ <vector> explained"
