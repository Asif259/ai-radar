"""Failover engine: try enabled providers in order; a failing provider cools down while the next one answers."""

from __future__ import annotations

import json
import re
import time
from typing import Callable

import httpx

from .providers import ContentError, ProviderError, build


class NoProviderAvailable(Exception):
    """No enabled provider, or every one failed or is cooling down."""


def public(cfg: dict) -> dict:
    """A provider config safe to show or log: never the key."""
    return {k: v for k, v in cfg.items() if k != "api_key"}


class Engine:
    def __init__(self, configs: list[dict], *, http: httpx.Client | None = None, factory: Callable = build,
                 clock: Callable[[], float] = time.monotonic, cooldown_s: float = 300):
        self.configs = [c for c in configs if c.get("enabled") and c.get("model")]  # no model = not ready
        self.http = http or httpx.Client(timeout=120)  # local models can be slow
        self.factory, self.clock, self.cooldown_s = factory, clock, cooldown_s
        self._cool_until: dict[str, float] = {}
        self._adapters: dict[str, object] = {}

    @property
    def has_providers(self) -> bool:
        return bool(self.configs)

    def _adapter(self, cfg: dict):
        if cfg["id"] not in self._adapters:
            self._adapters[cfg["id"]] = self.factory(cfg, self.http)
        return self._adapters[cfg["id"]]

    def complete(self, system: str, prompt: str, max_tokens: int = 4096) -> tuple[str, dict]:
        """Text from the first provider that answers, and that provider's public config."""
        errors = []
        for cfg in self.configs:
            if self._cool_until.get(cfg["id"], 0) > self.clock():
                errors.append(f"{cfg['label']}: cooling down")
                continue
            try:
                return self._adapter(cfg).complete(system, prompt, max_tokens), public(cfg)
            except ContentError:
                raise  # the provider works, this answer was unusable: no cooldown, no failover
            except ProviderError as exc:
                self._cool_until[cfg["id"]] = self.clock() + self.cooldown_s
                errors.append(f"{cfg['label']}: {exc}")
            except Exception as exc:  # any other adapter bug or SDK surprise still fails over
                self._cool_until[cfg["id"]] = self.clock() + self.cooldown_s
                errors.append(f"{cfg['label']}: {type(exc).__name__}")  # type only: text may hold secrets
        raise NoProviderAvailable("; ".join(errors) or "no AI provider enabled")

    def complete_json(self, system: str, prompt: str, max_tokens: int = 4096) -> tuple[object, dict]:
        text, used = self.complete(system, prompt, max_tokens)
        return parse_json(text), used


def parse_json(text: str):
    """JSON from a model reply, tolerating ```json fences or prose around one object/array."""
    if len(text) > 1_000_000:
        raise ContentError("answer too long")
    candidates = [text]
    # No \s* before the lazy group: together they backtrack quadratically on an unclosed fence.
    if m := re.search(r"```(?:json)?(.*?)```", text, re.S):
        candidates.append(m.group(1))
    for open_, close in ("{}", "[]"):
        i, j = text.find(open_), text.rfind(close)
        if i != -1 and j > i:
            candidates.append(text[i:j + 1])
    for c in candidates:
        try:
            return json.loads(c)
        except ValueError:
            continue
    raise ContentError("answer was not valid JSON")
