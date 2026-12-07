"""Provider adapters. Each one turns (system, prompt) into text, or raises:

- ProviderError: the provider is at fault (rate limit, auth, server error, timeout). The engine cools it
  down and tries the next provider.
- ContentError: the provider answered but the answer is unusable (refusal, truncated, empty). No cooldown.

Error messages never contain request URLs or keys.
"""

from __future__ import annotations

import json
import re
import time

import httpx

# Limits on what a provider endpoint can make us hold or wait for.
MAX_BYTES = 5_000_000
DEADLINE_S = 180  # whole response; httpx's own timeout only covers each read


class ProviderError(Exception):
    """The provider failed; try another one."""


class ContentError(Exception):
    """The provider answered, but not with usable content."""


def _request(name: str, http: httpx.Client, method: str, url: str, **kw) -> dict:
    """One request, with a size cap and a total deadline, returning decoded JSON."""
    started, body = time.monotonic(), bytearray()
    try:
        with http.stream(method, url, **kw) as r:
            if r.is_error:
                raise ProviderError(f"{name}: HTTP {r.status_code}")
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise ProviderError(f"{name}: response too large")
                if time.monotonic() - started > DEADLINE_S:
                    raise ProviderError(f"{name}: response too slow")
    except httpx.ConnectError as exc:
        raise ProviderError(f"{name}: cannot connect (is the server running? is the URL right?)") from exc
    except httpx.TimeoutException as exc:
        raise ProviderError(f"{name}: timed out") from exc
    except httpx.HTTPError as exc:
        raise ProviderError(f"{name}: {type(exc).__name__}") from exc
    try:
        return json.loads(bytes(body))
    except (ValueError, RecursionError) as exc:
        raise ProviderError(f"{name}: response was not JSON") from exc


class OpenAICompat:
    """Any server speaking the OpenAI chat-completions API: OpenAI, OpenRouter, Groq, DeepSeek, Ollama, LM Studio."""

    def __init__(self, base_url: str, api_key: str | None, model: str, http: httpx.Client):
        self.base, self.model, self.http = base_url.rstrip("/"), model, http
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # OpenAI's own API wants max_completion_tokens (newer models reject max_tokens); other servers use max_tokens.
        self.limit_field = "max_completion_tokens" if "api.openai.com" in self.base else "max_tokens"

    def complete(self, system: str, prompt: str, max_tokens: int) -> str:
        data = _request("openai_compat", self.http, "POST", f"{self.base}/chat/completions", headers=self.headers, json={
            "model": self.model, self.limit_field: max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        })
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            choice, text = {}, None
        if choice.get("finish_reason") == "length":
            raise ContentError("openai_compat: answer cut off at the token limit")
        if not text:
            raise ContentError("openai_compat: empty answer")
        return text

    def list_models(self) -> list[str]:
        data = _request("openai_compat", self.http, "GET", f"{self.base}/models", headers=self.headers)
        return sorted(m["id"] for m in data.get("data", []))


class Gemini:
    """Google Gemini via its native REST API. The key travels in a header, never in the URL."""

    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, api_key: str, model: str, http: httpx.Client):
        self.model, self.http = model, http
        self.headers = {"x-goog-api-key": api_key}

    def complete(self, system: str, prompt: str, max_tokens: int) -> str:
        data = _request(
            "gemini", self.http, "POST", f"{self.BASE}/models/{self.model}:generateContent", headers=self.headers, json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": max_tokens},
            })
        cand = (data.get("candidates") or [{}])[0]
        if cand.get("finishReason") == "MAX_TOKENS":
            raise ContentError("gemini: answer cut off at the token limit")
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        if not text:
            raise ContentError("gemini: empty or blocked answer")
        return text

    def list_models(self) -> list[str]:
        data = _request("gemini", self.http, "GET", f"{self.BASE}/models", headers=self.headers,
                        params={"pageSize": 1000})
        return sorted(m["name"].removeprefix("models/") for m in data.get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []))


# Claude models that accept output_config.effort; anything else is sent without it.
EFFORT_MODELS = re.compile(r"claude-(fable|mythos|opus-5|sonnet-5|haiku-5|opus-4-[5-9]|sonnet-4-6)")


class Anthropic:
    """Anthropic Claude via the official SDK. With no key, the SDK's own credentials apply
    (ANTHROPIC_API_KEY or an `ant auth login` profile)."""

    def __init__(self, api_key: str | None, model: str, client=None):
        self.model = model
        self._key, self._client = api_key, client

    @property
    def client(self):
        if self._client is None:
            import anthropic  # imported lazily: projects without Claude need not install it
            opts = {"timeout": 120, "max_retries": 1}  # SDK default is 600 s x 3 tries
            try:
                self._client = anthropic.Anthropic(api_key=self._key, **opts) if self._key else anthropic.Anthropic(**opts)
            except anthropic.AnthropicError as exc:
                raise ProviderError("anthropic: no credentials") from exc
        return self._client

    def _call(self, fn):
        import anthropic
        try:
            return fn()
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"anthropic: HTTP {exc.status_code}") from exc
        except anthropic.AnthropicError as exc:  # connection errors, timeouts
            raise ProviderError(f"anthropic: {type(exc).__name__}") from exc
        except TypeError as exc:  # the SDK raises this when it finds no credentials at all
            raise ProviderError("anthropic: no credentials (add a key, or run `ant auth login`)") from exc

    def complete(self, system: str, prompt: str, max_tokens: int) -> str:
        kw = {"model": self.model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": prompt}]}
        if EFFORT_MODELS.match(self.model):  # older models reject effort with HTTP 400
            kw["output_config"] = {"effort": "low"}
        msg = self._call(lambda: self.client.messages.create(**kw))
        if msg.stop_reason == "max_tokens":
            raise ContentError("anthropic: answer cut off at the token limit")
        if msg.stop_reason == "refusal":
            raise ContentError("anthropic: declined to answer")
        text = "".join(b.text for b in msg.content if b.type == "text")
        if not text:
            raise ContentError("anthropic: empty answer")
        return text

    def list_models(self) -> list[str]:
        return sorted((m.id for m in self._call(lambda: list(self.client.models.list()))), reverse=True)


# Ready-made settings for the UI. Base URLs are editable; local servers need no key.
PRESETS: dict[str, dict] = {
    "gemini": {"kind": "gemini", "label": "Google Gemini", "needs_key": True},
    "anthropic": {"kind": "anthropic", "label": "Anthropic Claude", "needs_key": False},
    "openai": {"kind": "openai_compat", "label": "OpenAI", "base_url": "https://api.openai.com/v1", "needs_key": True},
    "openrouter": {"kind": "openai_compat", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                   "needs_key": True},
    "groq": {"kind": "openai_compat", "label": "Groq", "base_url": "https://api.groq.com/openai/v1", "needs_key": True},
    "deepseek": {"kind": "openai_compat", "label": "DeepSeek", "base_url": "https://api.deepseek.com/v1",
                 "needs_key": True},
    "ollama": {"kind": "openai_compat", "label": "Ollama (local)", "base_url": "http://localhost:11434/v1",
               "needs_key": False},
    "lmstudio": {"kind": "openai_compat", "label": "LM Studio (local)", "base_url": "http://localhost:1234/v1",
                 "needs_key": False},
    "custom": {"kind": "openai_compat", "label": "Custom (OpenAI-compatible)", "base_url": "", "needs_key": False},
}


def build(cfg: dict, http: httpx.Client):
    """Provider config dict -> adapter. See ProviderStore for the config shape."""
    kind, key, model = cfg["kind"], cfg.get("api_key") or None, cfg.get("model", "")
    if kind == "gemini":
        if not key:
            raise ProviderError("gemini: no API key")
        return Gemini(key, model, http)
    if kind == "anthropic":
        return Anthropic(key, model)
    if kind == "openai_compat":
        return OpenAICompat(cfg.get("base_url", ""), key, model, http)
    raise ProviderError(f"unknown provider kind {kind!r}")
