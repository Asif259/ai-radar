from starlette.testclient import TestClient
from streamlit.testing.v1 import AppTest


def test_credit_in_head_and_humans_txt():
    from server import app

    client = TestClient(app, base_url="http://localhost")
    page = client.get("/")
    assert '<meta name="author" content="Moh Asraful Hasan Asif">' in page.text
    assert "<!-- Designed & built by Moh Asraful Hasan Asif -->" in page.text
    assert page.headers["x-frame-options"] == "DENY"
    assert "Developer: Moh Asraful Hasan Asif" in client.get("/humans.txt").text


def test_footer_shows_even_when_there_is_no_data(tmp_path, monkeypatch):
    monkeypatch.setenv("INTEL_DB", str(tmp_path / "empty.db"))
    monkeypatch.setenv("INTEL_PROVIDERS", str(tmp_path / "providers.json"))
    at = AppTest.from_file("../app.py").run(timeout=30)
    assert any("Designed & built by [Ashraful Asif]" in c.value for c in at.caption)
