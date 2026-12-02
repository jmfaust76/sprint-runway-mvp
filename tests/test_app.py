"""The Streamlit app runs end to end (headless). Claude is never called: the button is not clicked."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "src" / "app.py")


def _run(monkeypatch, demo: bool = False, key: str | None = None) -> AppTest:
    monkeypatch.setenv("SPRINTRUNWAY_DEMO", "1" if demo else "0")
    import ai_summary
    monkeypatch.setattr(ai_summary, "load_env", lambda: None)      # ignore a real .env during tests
    if key:
        monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    else:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    return at


def _html(at: AppTest) -> str:
    return " ".join(str(h.proto.body) for h in at.get("html"))


def test_app_renders_all_tabs(monkeypatch):
    at = _run(monkeypatch)
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Leadership", "Details", "Products", "Changes", "Reports"]
    html = _html(at)
    assert "Decisions needed" in html and "Portfolio runway" in html and "What happens when" in html and "Weekly burn" in html
    assert any(b.key == "write_reports" for b in at.button)


def test_summary_button_needs_a_key(monkeypatch):
    without = _run(monkeypatch)
    assert not any(b.key == "ai_write" for b in without.button)
    assert any("ANTHROPIC_API_KEY" in c.value for c in without.caption)
    with_key = _run(monkeypatch, key="sk-test-not-real")
    assert any(b.key == "ai_write" for b in with_key.button)


def test_demo_mode_hides_writing_and_stays_on_sample_data(monkeypatch):
    at = _run(monkeypatch, demo=True)
    assert not at.exception
    assert not any(b.key in ("write_reports", "write_reports_tab", "ai_write") for b in at.button)
    assert not any(s.key == "client" for s in at.selectbox)


def test_product_filter_shows_only_that_tier(monkeypatch):
    at = _run(monkeypatch)
    at.segmented_control(key="tier_filter").set_value("Critical").run()
    html = _html(at)
    assert "<h3>GAMMA</h3>" in html and "<h3>BETA</h3>" not in html


@pytest.mark.parametrize("folder", ["/definitely/not/here"])
def test_bad_folder_shows_a_clear_error(monkeypatch, folder):
    at = _run(monkeypatch)
    at.selectbox(key="client").set_value("Custom folder…").run()
    at.text_input(key="custom_dir").input(folder).run()
    assert not at.exception
    assert at.error and "Can't load" in at.error[0].value
