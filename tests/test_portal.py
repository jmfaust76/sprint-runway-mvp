"""Private client pages: access list, uploads, isolation between clients, and the app's signed-in views."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import forecast_engine as fe
import portal as pt

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / "src" / "app.py")
CFG = fe.ForecastConfig(as_of_date=date(2026, 11, 21))


def sample_workbook() -> bytes:
    """The bundled sample data as a filled-in template workbook."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for key, name in fe.CsvSource.FILES.items():
            pd.read_csv(fe.DEFAULT_DATA_DIR / name, dtype=str, keep_default_na=False).to_excel(
                xw, sheet_name=Path(name).stem, index=False)
    return buf.getvalue()


@pytest.fixture
def store(tmp_path):
    s = pt.LocalStore(tmp_path / "portal")
    s.save_client(pt.Client("acme", "Acme Corp", ["vp@acme.com"]))
    s.save_client(pt.Client("globex", "Globex", ["cto@globex.com"]))
    return s


def test_access_list_matches_emails_case_insensitively(store):
    assert pt.client_for(store, " VP@Acme.com ").client_id == "acme"
    assert pt.client_for(store, "someone@else.com") is None


def test_one_email_cannot_belong_to_two_clients(store):
    with pytest.raises(pt.PortalError):
        store.save_client(pt.Client("initech", "Initech", ["vp@acme.com"]))


def test_bad_emails_are_rejected():
    with pytest.raises(pt.PortalError):
        pt.parse_emails("vp@acme.com, not-an-email")
    assert pt.parse_emails("A@x.com\nb@y.org; a@x.com") == ["a@x.com", "b@y.org"]


def test_store_refuses_a_folder_inside_the_repo():
    with pytest.raises(pt.PortalError):
        pt.LocalStore(ROOT / "portal-data")


def test_upload_writes_brief_and_keeps_clients_apart(store):
    acme = pt.client_for(store, "vp@acme.com")
    up = pt.process_upload(store, acme, "acme.xlsx", sample_workbook(), "vp@acme.com", CFG, write_summary=False)
    assert (up.products, up.at_risk) == (4, 2)
    out = store.output_dir("acme")
    assert (out / fe.REPORT_FILENAME).exists() and (out / fe.SNAPSHOT_FILENAME).exists()
    assert store.uploads("globex") == [] and not any(store.output_dir("globex").iterdir())
    second = pt.process_upload(store, acme, "acme.xlsx", sample_workbook(), "vp@acme.com", CFG, write_summary=False)
    assert any("No material changes" in line for line in second.changes)
    assert len(store.uploads("acme")) == 2


def test_bad_upload_is_explained_and_not_kept(store):
    acme = pt.client_for(store, "vp@acme.com")
    with pytest.raises(pt.PortalError, match="couldn't use"):
        pt.process_upload(store, acme, "junk.xlsx", b"not a workbook", "vp@acme.com", CFG)
    with pytest.raises(pt.PortalError, match=".xlsx"):
        pt.process_upload(store, acme, "data.csv", b"a,b", "vp@acme.com", CFG)
    assert store.uploads("acme") == []


def test_upload_summary_uses_claude_and_lands_in_the_brief(store, result):
    from test_ai_summary import GOOD, FakeClient
    acme = pt.client_for(store, "vp@acme.com")
    up = pt.process_upload(store, acme, "acme.xlsx", sample_workbook(), "vp@acme.com", CFG,
                           claude_client=FakeClient(GOOD))
    assert up.summary_status == "written"
    assert "## Executive Summary" in (store.output_dir("acme") / fe.REPORT_FILENAME).read_text()


def test_delete_client_data_removes_everything(store):
    acme = pt.client_for(store, "vp@acme.com")
    pt.process_upload(store, acme, "acme.xlsx", sample_workbook(), "vp@acme.com", CFG, write_summary=False)
    store.delete_client_data("acme")
    assert store.uploads("acme") == []


# ---------------------------------------------------------------- the app, signed in (dev user)
def _app(monkeypatch, tmp_path, email: str, admins: str = "") -> AppTest:
    monkeypatch.setenv("SPRINTRUNWAY_DEMO", "1")
    monkeypatch.setenv("SPRINTRUNWAY_DEV_USER", email)
    monkeypatch.setenv("SPRINTRUNWAY_PORTAL_DIR", str(tmp_path / "portal"))
    monkeypatch.setenv("SPRINTRUNWAY_ADMINS", admins)
    monkeypatch.delenv("SUPABASE_URL", raising=False)          # always the local test folder, never the live bucket
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    import ai_summary
    monkeypatch.setattr(ai_summary, "load_env", lambda: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    return at


def _html(at) -> str:
    return " ".join(str(h.proto.body) for h in at.get("html"))


def test_client_sees_welcome_then_their_own_dashboard(monkeypatch, tmp_path):
    s = pt.LocalStore(tmp_path / "portal")
    s.save_client(pt.Client("acme", "Acme Corp", ["vp@acme.com"]))
    at = _app(monkeypatch, tmp_path, "vp@acme.com")
    assert not at.exception
    assert "Get your brief" in _html(at) and not any(b.key == "write_reports" for b in at.button)
    pt.process_upload(s, s.clients()[0], "acme.xlsx", sample_workbook(), "vp@acme.com",
                      fe.ForecastConfig(as_of_date=date.today()), write_summary=False)
    at = _app(monkeypatch, tmp_path, "vp@acme.com")
    assert not at.exception
    html = _html(at)
    assert "Acme Corp" in html and "Decisions needed" in html and "This is a demo" not in html
    assert not any(sb.key == "client" for sb in at.selectbox)


def test_unknown_email_is_told_and_stopped(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path, "stranger@nowhere.com")
    assert not at.exception
    assert any("isn't set up" in m.value for m in at.markdown)
    assert "Decisions needed" not in _html(at)


def test_admin_can_add_a_client(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path, "me@sprintrunway.com", admins="me@sprintrunway.com")
    assert not at.exception
    at.selectbox(key="client").set_value("Manage clients").run()
    assert any(getattr(b, "label", "") == "Download the blank template" for b in at.get("download_button"))
    at.text_input[0].input("Initech")
    at.text_area[0].input("boss@initech.com")
    form_submit = [b for b in at.get("button") if getattr(b, "label", "") == "Save client"]
    assert form_submit, "save button present"
    form_submit[0].click().run()
    assert not at.exception
    assert pt.client_for(pt.LocalStore(tmp_path / "portal"), "boss@initech.com").name == "Initech"
