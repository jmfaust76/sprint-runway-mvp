"""The Streamlit app runs end to end (headless). Claude is never called: the button is not clicked."""

from __future__ import annotations

import re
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


def _go(at: AppTest, view: str) -> AppTest:
    at.segmented_control(key="nav").set_value(view).run()
    assert not at.exception, view
    return at


def test_dashboard_is_the_default_view(monkeypatch):
    at = _run(monkeypatch)
    assert not at.exception
    assert at.segmented_control(key="nav").options == ["Dashboard", "Products", "How it works"]
    html = _html(at)
    for text in ("may run out of money before Mar 31", "Decisions needed", "Money left, by product", "When will the work be done?",
                 "All products"):
        assert text in html
    assert any(b.key == "write_reports" for b in at.button)


def test_products_view_has_one_section_per_product(monkeypatch):
    at = _go(_run(monkeypatch, demo=True), "Products")
    assert len(at.expander) == 4 and "Product 1" in at.expander[0].label
    text = " ".join(m.value for m in at.markdown)
    assert "Recommended actions" in text and "Contractors leaving" in text and "EMP-11" in text
    assert ", ," not in text and "on Mar 12, 38% of spending" in text


def test_settings_live_on_how_it_works_and_reach_every_view(monkeypatch):
    at = _go(_run(monkeypatch, demo=True), "How it works")
    assert at.slider(key="buffer_weeks").value == 2
    at.slider(key="buffer_weeks").set_value(8).run()
    _go(at, "Dashboard")
    assert "3 of 4 products" in _html(at) or "4 of 4 products" in _html(at)          # wider grace period, more warnings
    assert any("What-if settings are on" in i.value for i in at.info)
    _go(at, "How it works")
    assert at.slider(key="buffer_weeks").value == 8
    at.button(key="reset").click().run()
    assert at.slider(key="buffer_weeks").value == 2
    assert "2 of 4 products" in _html(_go(at, "Dashboard"))


def test_public_demo_ends_with_a_call_to_action(monkeypatch):
    at = _run(monkeypatch, demo=True)
    assert "See this for your own teams" in _html(at) and "Sample Business (example data)" in _html(at)
    assert any(b.key == "trial_cta" for b in at.button)
    _go(at, "How it works")
    assert "What changed" not in _html(at)
    assert "See this for your own teams" not in _html(_run(monkeypatch))             # not on your own Mac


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


@pytest.mark.parametrize("folder", ["/definitely/not/here"])
def test_bad_folder_shows_a_clear_error(monkeypatch, folder):
    at = _run(monkeypatch)
    at.selectbox(key="client").set_value("Custom folder…").run()
    at.text_input(key="custom_dir").input(folder).run()
    assert not at.exception
    assert at.error and "Can't load" in at.error[0].value


def test_home_page_trial_link_opens_sign_in_not_the_demo(monkeypatch):
    monkeypatch.setenv("SPRINTRUNWAY_DEMO", "1")
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["page"] = "signin"
    at.run()
    assert not at.exception
    assert any(b.key == "signin_page" for b in at.button)
    assert "may run out of money" not in _html(at)


def test_home_page_links_and_images_exist():
    docs = Path(APP).parent.parent / "docs"
    page = (docs / "index.html").read_text()
    for src in set(re.findall(r'(?:src|srcset|href)="(img/[^"]+)"', page)):
        assert (docs / src).is_file(), src
    assert "/?page=signin" in page and "four" not in page.lower().replace("four short tabs", "")
