from pathlib import Path

from streamlit.testing.v1 import AppTest

from intel import db

ROOT = Path(__file__).parent.parent


def test_public_copy_has_no_way_to_write_or_touch_keys(tmp_path, monkeypatch):
    path = tmp_path / "public.db"
    db.connect(path)
    monkeypatch.setenv("INTEL_DB", str(path))
    monkeypatch.setenv("INTEL_PROVIDERS", str(tmp_path / "providers.json"))
    monkeypatch.setenv("INTEL_PUBLIC", "1")
    at = AppTest.from_file(str(ROOT / "app.py")).run(timeout=30)
    assert not at.exception
    assert not at.button
    assert "uv run" not in " ".join(i.value for i in at.info)
