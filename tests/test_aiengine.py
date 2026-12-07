import json
import os
import stat
from types import SimpleNamespace

import httpx
import pytest

from aiengine import ContentError, Engine, NoProviderAvailable, ProviderError, ProviderStore, providers


# ---------- engine: failover, cooldown, content faults ----------

class Fake:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def complete(self, system, prompt, max_tokens):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def engine_with(fakes, clock=lambda: 0.0, cooldown_s=300):
    cfgs = [{"id": name, "kind": "fake", "label": name, "model": "m", "enabled": True} for name in fakes]
    return Engine(cfgs, factory=lambda cfg, http: fakes[cfg["id"]], clock=clock, cooldown_s=cooldown_s)


def test_429_fails_over_to_next_provider():
    a, b = Fake([ProviderError("HTTP 429")]), Fake(["ok"])
    text, used = engine_with({"a": a, "b": b}).complete("s", "p")
    assert text == "ok" and used["id"] == "b"


def test_cooldown_skips_provider_until_it_expires():
    now = [0.0]
    a, b = Fake([ProviderError("HTTP 429"), "a-back"]), Fake(["b1", "b2"])
    eng = engine_with({"a": a, "b": b}, clock=lambda: now[0], cooldown_s=60)
    eng.complete("s", "p")
    assert eng.complete("s", "p")[0] == "b2" and a.calls == 1  # a still cooling down
    now[0] = 61
    assert eng.complete("s", "p")[0] == "a-back"


def test_content_error_no_cooldown_no_failover():
    a, b = Fake([ContentError("bad json"), "a-ok"]), Fake(["never"])
    eng = engine_with({"a": a, "b": b})
    with pytest.raises(ContentError):
        eng.complete("s", "p")
    assert b.calls == 0
    assert eng.complete("s", "p")[0] == "a-ok"


def test_all_failing_raises_with_reasons():
    eng = engine_with({"a": Fake([ProviderError("HTTP 401")]), "b": Fake([ProviderError("timeout")])})
    with pytest.raises(NoProviderAvailable) as exc:
        eng.complete("s", "p")
    assert "HTTP 401" in str(exc.value) and "timeout" in str(exc.value)


def test_disabled_and_empty():
    cfgs = [{"id": "a", "kind": "fake", "label": "a", "model": "m", "enabled": False}]
    assert not Engine(cfgs).has_providers
    assert not Engine([]).has_providers
    with pytest.raises(NoProviderAvailable):
        Engine([]).complete("s", "p")


def test_complete_json_parses_fenced_and_rejects_garbage():
    eng = engine_with({"a": Fake(['Sure:\n```json\n{"x": 1}\n```', "no json here"])})
    assert eng.complete_json("s", "p")[0] == {"x": 1}
    with pytest.raises(ContentError):
        eng.complete_json("s", "p")


# ---------- adapters ----------

def http(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_openai_compat_request_and_reply():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    p = providers.OpenAICompat("http://localhost:11434/v1", None, "llama3", http(handler))
    assert p.complete("sys", "user", 100) == "hi"
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/chat/completions" and body["model"] == "llama3"
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert "authorization" not in seen[0].headers  # local servers need no key


@pytest.mark.parametrize("status", [401, 429, 500, 503])
def test_openai_compat_provider_faults(status):
    p = providers.OpenAICompat("https://api.example/v1", "SECRET", "m", http(lambda r: httpx.Response(status)))
    with pytest.raises(ProviderError) as exc:
        p.complete("s", "u", 10)
    assert str(status) in str(exc.value) and "SECRET" not in str(exc.value)


def test_openai_compat_timeout_is_provider_fault():
    def boom(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(ProviderError):
        providers.OpenAICompat("http://x/v1", None, "m", http(boom)).complete("s", "u", 10)


def test_openai_compat_list_models():
    p = providers.OpenAICompat("http://x/v1", None, "", http(
        lambda r: httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})))
    assert p.list_models() == ["a", "b"]


def test_gemini_key_in_header_not_url():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "hey"}]}}]})

    p = providers.Gemini("SECRET", "some-model", http(handler))
    assert p.complete("sys", "user", 50) == "hey"
    assert "SECRET" not in str(seen[0].url) and seen[0].headers["x-goog-api-key"] == "SECRET"
    assert seen[0].url.path.endswith("/models/some-model:generateContent")


def test_gemini_error_hides_key():
    p = providers.Gemini("SECRET", "m", http(lambda r: httpx.Response(429)))
    with pytest.raises(ProviderError) as exc:
        p.complete("s", "u", 10)
    assert "SECRET" not in str(exc.value)


def test_gemini_list_models_strips_prefix():
    p = providers.Gemini("k", "", http(lambda r: httpx.Response(200, json={"models": [
        {"name": "models/m-2", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}]})))
    assert p.list_models() == ["m-2"]


class StubMessages:
    def __init__(self, reply=None, exc=None):
        self.reply, self.exc, self.kwargs = reply, exc, None

    def create(self, **kw):
        self.kwargs = kw
        if self.exc:
            raise self.exc
        return self.reply


def anthropic_with(messages):
    return providers.Anthropic(None, "claude-haiku-5-5", client=SimpleNamespace(messages=messages))


def test_anthropic_returns_text_blocks_only():
    reply = SimpleNamespace(stop_reason="end_turn", content=[
        SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text="done")])
    m = StubMessages(reply)
    assert anthropic_with(m).complete("sys", "user", 100) == "done"
    assert m.kwargs["system"] == "sys" and "temperature" not in m.kwargs


@pytest.mark.parametrize("reason", ["refusal", "max_tokens"])
def test_anthropic_unusable_stop_is_content_error(reason):
    reply = SimpleNamespace(stop_reason=reason, content=[])
    with pytest.raises(ContentError):
        anthropic_with(StubMessages(reply)).complete("s", "u", 10)


def test_anthropic_api_errors_are_provider_faults():
    import anthropic
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIConnectionError(request=req)
    with pytest.raises(ProviderError):
        anthropic_with(StubMessages(exc=err)).complete("s", "u", 10)


# ---------- store ----------

def test_store_roundtrip_permissions_and_masking(tmp_path):
    path = tmp_path / "sub" / "providers.json"
    store = ProviderStore(path)
    assert store.load() == []
    store.save([{"id": "g", "kind": "gemini", "label": "Gemini", "api_key": "SECRET-1234", "model": "m",
                 "enabled": True}])
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert store.load()[0]["api_key"] == "SECRET-1234"
    public = store.public()
    assert public[0]["has_key"] is True and "api_key" not in public[0]
    assert "SECRET" not in json.dumps(public)


def test_store_save_keeps_key_when_blank(tmp_path):
    store = ProviderStore(tmp_path / "p.json")
    store.upsert({"id": "g", "kind": "gemini", "label": "G", "api_key": "SECRET", "model": "a", "enabled": True})
    store.upsert({"id": "g", "kind": "gemini", "label": "G", "api_key": "", "model": "b", "enabled": True})
    saved = store.load()[0]
    assert saved["api_key"] == "SECRET" and saved["model"] == "b"


def test_store_move_and_delete(tmp_path):
    store = ProviderStore(tmp_path / "p.json")
    for n in "abc":
        store.upsert({"id": n, "kind": "openai_compat", "label": n, "model": "m", "enabled": True})
    store.move("c", -1)
    assert [p["id"] for p in store.load()] == ["a", "c", "b"]
    store.delete("a")
    assert [p["id"] for p in store.load()] == ["c", "b"]


def test_package_has_no_project_imports():
    import pathlib
    src = "".join(p.read_text() for p in pathlib.Path("aiengine").glob("*.py"))
    assert "intel" not in src  # portable: copy the folder into any project


# ---------- review fixes ----------

def test_unexpected_exception_fails_over_without_leaking_text():
    a, b = Fake([TypeError("Could not resolve authentication SECRET-ish detail")]), Fake(["ok"])
    eng = engine_with({"a": a, "b": b})
    assert eng.complete("s", "p")[0] == "ok"
    with pytest.raises(NoProviderAvailable) as exc:
        engine_with({"a": Fake([TypeError("SECRET-ish")])}).complete("s", "p")
    assert "TypeError" in str(exc.value) and "SECRET" not in str(exc.value)


def test_enabled_without_model_is_not_used():
    cfgs = [{"id": "a", "kind": "fake", "label": "a", "model": "", "enabled": True}]
    assert not Engine(cfgs).has_providers


def test_corrupt_store_is_moved_aside_not_crashing(tmp_path):
    path = tmp_path / "providers.json"
    path.write_text("{")
    assert ProviderStore(path).load() == []
    assert not path.exists() and list(tmp_path.glob("providers.json.corrupt-*"))


@pytest.mark.parametrize("model,effort", [
    ("claude-haiku-5-5", True), ("claude-opus-5-5", True), ("claude-sonnet-4-6", True),
    ("claude-sonnet-4-5", False), ("claude-opus-4-1", False), ("claude-3-5-haiku-latest", False),
])
def test_anthropic_effort_only_for_models_that_accept_it(model, effort):
    reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="x")])
    m = StubMessages(reply)
    providers.Anthropic(None, model, client=SimpleNamespace(messages=m)).complete("s", "u", 10)
    assert ("output_config" in m.kwargs) is effort


def test_anthropic_client_uses_short_timeout(monkeypatch):
    import anthropic
    seen = {}
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: seen.update(kw) or SimpleNamespace())
    providers.Anthropic("k", "m").client
    assert seen["timeout"] == 120 and seen["max_retries"] == 1


def test_openai_official_uses_max_completion_tokens():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    providers.OpenAICompat("https://api.openai.com/v1", "k", "m", http(handler)).complete("s", "u", 50)
    providers.OpenAICompat("http://localhost:11434/v1", None, "m", http(handler)).complete("s", "u", 50)
    assert seen[0].get("max_completion_tokens") == 50 and "max_tokens" not in seen[0]
    assert seen[1].get("max_tokens") == 50


def test_truncated_answers_are_content_errors():
    oa = providers.OpenAICompat("http://x/v1", None, "m", http(lambda r: httpx.Response(200, json={
        "choices": [{"finish_reason": "length", "message": {"content": "{\"items\": ["}}]})))
    with pytest.raises(ContentError, match="cut off"):
        oa.complete("s", "u", 10)
    gm = providers.Gemini("k", "m", http(lambda r: httpx.Response(200, json={"candidates": [
        {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{\"a\""}]}}]})))
    with pytest.raises(ContentError, match="cut off"):
        gm.complete("s", "u", 10)
