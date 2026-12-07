import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.toml"


def providers_path() -> Path:
    """AI provider settings incl. keys (0600, git-ignored), or the INTEL_PROVIDERS override."""
    return Path(os.environ.get("INTEL_PROVIDERS") or ROOT / "data" / "providers.json").resolve()


def db_path() -> Path:
    """data/intel.db in the project, or the INTEL_DB override (tests use it)."""
    return Path(os.environ.get("INTEL_DB") or ROOT / "data" / "intel.db").resolve()


def load(path: str | Path = CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)
