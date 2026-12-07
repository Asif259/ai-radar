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
    assert {b.key for b in at.button} == {"ai_providers", "summarize"}  # no Refresh: it writes shared data
    assert "uv run" not in " ".join(i.value for i in at.info)


def test_visitor_keys_stay_in_their_session_and_summaries_are_not_stored(tmp_path, monkeypatch):
    from test_app import everything_sent, seed

    from intel import enrich

    path, keys = tmp_path / "public.db", tmp_path / "providers.json"
    seed(path)
    monkeypatch.setenv("INTEL_DB", str(path))
    monkeypatch.setenv("INTEL_PROVIDERS", str(keys))
    monkeypatch.setenv("INTEL_PUBLIC", "1")
    monkeypatch.setattr(enrich, "preview", lambda rows, cfg, engine: ({rows[0]["id"]: ("MY SUMMARY", 7)}, None))
    at = AppTest.from_file(str(ROOT / "app.py"))
    at.session_state["providers"] = [{"id": "g", "kind": "gemini", "label": "Gemini", "api_key": "SECRET-XYZ",
                                      "model": "m", "enabled": True}]
    at.run(timeout=30)
    at.button(key="summarize").click().run(timeout=30)
    assert not at.exception
    assert "MY SUMMARY" in list(at.dataframe[0].value["AI summary"])
    assert db.connect(path).execute("SELECT count(*) FROM items WHERE ai_summary IS NOT NULL").fetchone()[0] == 0
    at.button(key="ai_providers").click().run(timeout=30)
    assert not at.exception
    assert not keys.exists()
    assert "SECRET-XYZ" not in everything_sent(at)
    # No local or typed-in server addresses on the hosted copy.
    assert not {"Ollama (local)", "Custom (OpenAI-compatible)"} & set(at.selectbox(key="new_preset").options)

    other = AppTest.from_file(str(ROOT / "app.py")).run(timeout=30)
    assert other.button(key="summarize").disabled
