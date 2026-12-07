"""Provider settings saved on this machine in one JSON file, readable only by the current user (0600).

Config shape (one dict per provider, list order = failover priority):
    {"id": str, "kind": "gemini" | "anthropic" | "openai_compat", "label": str,
     "base_url": str (openai_compat only), "api_key": str (optional), "model": str, "enabled": bool}
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
import uuid
from pathlib import Path

from .engine import public


class ProviderStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text())
            if isinstance(data, list):
                return data
        except ValueError:
            pass
        # Unreadable: move it aside (keys kept there for manual recovery) rather than crash or overwrite it.
        aside = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}")
        os.replace(self.path, aside)
        logging.getLogger(__name__).warning("provider settings unreadable; moved to %s", aside.name)
        return []

    def save(self, providers: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write a 0600 temp file, then rename: the file is never briefly world-readable or half-written.
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".providers-")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(providers, f, indent=2)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        os.chmod(self.path, 0o600)

    def public(self) -> list[dict]:
        """Everything except keys, plus has_key: safe to send to a UI."""
        return [{**public(p), "has_key": bool(p.get("api_key"))} for p in self.load()]

    def upsert(self, cfg: dict) -> str:
        """Add or replace by id. A blank api_key keeps the saved one."""
        items = self.load()
        cfg = dict(cfg)
        cfg.setdefault("id", uuid.uuid4().hex[:8])
        old = next((p for p in items if p["id"] == cfg["id"]), None)
        if old and not cfg.get("api_key"):
            cfg["api_key"] = old.get("api_key", "")
        items = [cfg if p["id"] == cfg["id"] else p for p in items] if old else items + [cfg]
        self.save(items)
        return cfg["id"]

    def move(self, provider_id: str, delta: int) -> None:
        items = self.load()
        i = next(n for n, p in enumerate(items) if p["id"] == provider_id)
        j = max(0, min(len(items) - 1, i + delta))
        items.insert(j, items.pop(i))
        self.save(items)

    def delete(self, provider_id: str) -> None:
        self.save([p for p in self.load() if p["id"] != provider_id])

    def set_enabled(self, provider_id: str, enabled: bool) -> None:
        self.save([{**p, "enabled": enabled} if p["id"] == provider_id else p for p in self.load()])
