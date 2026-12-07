import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.toml"


def db_path() -> Path:
    """data/intel.db in the project, or the INTEL_DB override (tests use it)."""
    return Path(os.environ.get("INTEL_DB") or ROOT / "data" / "intel.db").resolve()


def load(path: str | Path = CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)
