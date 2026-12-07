import json
from pathlib import Path

import httpx
import pytest

from intel.sources import SourceSkipped, reddit

RAW = json.loads((Path(__file__).parent / "fixtures" / "reddit_top.json").read_text())
KEYS = {"REDDIT_CLIENT_ID": "id", "REDDIT_CLIENT_SECRET": "secret"}


def test_reddit_normalize_fields():
    first = reddit.normalize(RAW, {})[0]
    assert first == {
        "source": "reddit",
        "source_id": "abc123",
        "title": "New open-weight model beats GPT on coding",
        "url": "https://www.reddit.com/r/LocalLLaMA/comments/abc123/new_openweight_model/",
        "author": "llm_fan",
        "description": "Benchmarks **inside** & links",
        "published_at": "2025-12-04T12:00:00+00:00",
        "engagement": 2150,
        "extra": {"subreddit": "LocalLLaMA", "num_comments": 312,
                  "link_url": "https://www.reddit.com/r/LocalLLaMA/comments/abc123/new_openweight_model/"},
    }


def test_reddit_empty_selftext_none():
    second = reddit.normalize(RAW, {})[1]
    assert second["description"] is None
    assert second["extra"]["link_url"] == "https://github.com/acme/agent-kit"


@pytest.mark.parametrize("env", [{}, {"REDDIT_CLIENT_ID": "id"}, {"REDDIT_CLIENT_SECRET": "s"}])
def test_reddit_skips_without_keys(env):
    with pytest.raises(SourceSkipped):
        reddit.fetch({"reddit": {"subreddits": ["x"]}}, env, httpx.Client())


def test_reddit_fetch_uses_token():
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.path == "/api/v1/access_token":
            return httpx.Response(200, json={"access_token": "tok", "token_type": "bearer"})
        return httpx.Response(200, json=RAW)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = reddit.fetch({"reddit": {"subreddits": ["LocalLLaMA", "ClaudeAI"]}}, KEYS, client)
    assert seen[0].url.host == "www.reddit.com" and seen[0].headers["authorization"].startswith("Basic ")
    listing = seen[1]
    assert listing.url.host == "oauth.reddit.com"
    assert listing.url.path == "/r/LocalLLaMA/top"
    assert listing.url.params["t"] == "week"
    assert listing.headers["authorization"] == "Bearer tok"
    assert len(got) == 2  # same posts from both subreddits de-duplicated


def test_reddit_one_subreddit_failing_keeps_others():
    def handler(req):
        if req.url.path == "/api/v1/access_token":
            return httpx.Response(200, json={"access_token": "tok"})
        if req.url.path.startswith("/r/Private"):
            return httpx.Response(403)
        return httpx.Response(200, json=RAW)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = reddit.fetch({"reddit": {"subreddits": ["Private", "LocalLLaMA"]}}, KEYS, client)
    assert len(got) == 2
