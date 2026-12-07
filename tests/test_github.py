import json
from pathlib import Path

import httpx

from intel.sources import github

RAW = json.loads((Path(__file__).parent / "fixtures" / "github_search.json").read_text())


def test_github_normalize_fields():
    first = github.normalize(RAW, {})[0]
    assert first == {
        "source": "github",
        "source_id": "acme/agent-kit",
        "title": "acme/agent-kit",
        "url": "https://github.com/acme/agent-kit",
        "author": "acme",
        "description": "Build agents fast",
        "published_at": "2026-11-20T08:00:00+00:00",
        "engagement": 1234,
        "extra": {"forks": 56, "language": "Python", "topics": ["llm", "ai-agents"],
                  "pushed_at": "2026-12-06T08:00:00Z"},
    }


def test_github_null_description_ok():
    second = github.normalize(RAW, {})[1]
    assert second["description"] is None
    assert second["extra"]["language"] is None and second["extra"]["topics"] == []


def test_github_no_token_no_auth_header():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=RAW)

    cfg = {"github": {"queries": ["topic:llm", "topic:mcp"]}}
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = github.fetch(cfg, {}, client)
    assert len(seen) == 2
    assert "authorization" not in seen[0].headers
    q = seen[0].url.params["q"]
    assert q.startswith("topic:llm created:>=")
    assert seen[0].url.params["sort"] == "stars"
    assert len(got) == 2  # same repos from both queries de-duplicated


def test_github_token_sent_when_set():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"items": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        github.fetch({"github": {"queries": ["x"]}}, {"GITHUB_TOKEN": "t0k"}, client)
    assert seen[0].headers["authorization"] == "Bearer t0k"


def test_github_one_query_429_keeps_others():
    def handler(req):
        if "topic:mcp" in req.url.params["q"]:
            return httpx.Response(429)
        return httpx.Response(200, json=RAW)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        got = github.fetch({"github": {"queries": ["topic:llm", "topic:mcp"]}}, {}, client)
    assert len(got) == 2


def test_github_all_queries_failing_raises():
    import pytest
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(403))) as client:
        with pytest.raises(httpx.HTTPStatusError):
            github.fetch({"github": {"queries": ["a", "b"]}}, {}, client)
