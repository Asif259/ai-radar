"""Multi-provider AI engine: Gemini, Claude and OpenAI-compatible servers with ordered failover.

Self-contained (no imports from the host project): copy this folder to reuse it.
See docs/multi-provider-ai-engine.md.
"""

from . import providers
from .engine import Engine, NoProviderAvailable, parse_json, public
from .providers import PRESETS, ContentError, ProviderError, build
from .store import ProviderStore

__all__ = ["Engine", "NoProviderAvailable", "ProviderStore", "ProviderError", "ContentError", "PRESETS",
           "build", "parse_json", "public", "providers"]
