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


# ---------------------------------------------------------------- self-serve trials
def test_trial_is_private_to_one_email_and_reused(store):
    t = pt.start_trial(store, "Jo@NewCo.com")
    assert t.trial and t.emails == ["jo@newco.com"] and t.client_id.startswith("trial-")
    assert pt.start_trial(store, "jo@newco.com").client_id == t.client_id       # same page next time
    assert pt.client_for(store, "pat@newco.com") is None                        # colleagues don't share it
    assert pt.start_trial(store, "vp@acme.com").client_id == "acme"             # existing clients stay put


def test_trial_upload_cap_counts_only_good_uploads_and_survives_delete(store):
    t = pt.start_trial(store, "jo@newco.com")
    with pytest.raises(pt.PortalError):
        pt.process_upload(store, t, "junk.xlsx", b"not a workbook", "jo@newco.com", CFG)
    for _ in range(pt.TRIAL_MAX_UPLOADS):
        pt.process_upload(store, t, "a.xlsx", sample_workbook(), "jo@newco.com", CFG, write_summary=False)
    assert pt.trial_uploads_left(pt.client_for(store, "jo@newco.com")) == 0
    store.delete_client_data(t.client_id)
    with pytest.raises(pt.PortalError, match="free trial"):
        pt.process_upload(store, pt.client_for(store, "jo@newco.com"), "a.xlsx", sample_workbook(),
                          "jo@newco.com", CFG, write_summary=False)


def test_convert_trial_keeps_uploads_and_lifts_the_cap(store):
    t = pt.start_trial(store, "jo@newco.com")
    pt.process_upload(store, t, "a.xlsx", sample_workbook(), "jo@newco.com", CFG, write_summary=False)
    c = pt.convert_trial(store, t.client_id, "NewCo", ["pat@newco.com"])
    assert (c.name, c.trial, c.emails) == ("NewCo", False, ["jo@newco.com", "pat@newco.com"])
    assert pt.trial_uploads_left(c) is None and len(store.uploads(t.client_id)) == 1
    with pytest.raises(pt.PortalError, match="already a client"):
        pt.convert_trial(store, pt.start_trial(store, "x@y.com").client_id, "Acme Corp", [])


def test_adding_a_client_whose_email_has_a_trial_points_to_convert(store):
    pt.start_trial(store, "jo@newco.com")
    with pytest.raises(pt.PortalError, match="Convert a trial"):
        store.save_client(pt.Client("newco", "NewCo", ["jo@newco.com"]))


# ---------------------------------------------------------------- the app, signed in (dev user)
def _app(monkeypatch, tmp_path, email: str, admins: str = "", trials: str = "1", page: str = "") -> AppTest:
    monkeypatch.setenv("SPRINTRUNWAY_DEMO", "1")
    monkeypatch.setenv("SPRINTRUNWAY_DEV_USER", email)
    monkeypatch.setenv("SPRINTRUNWAY_PORTAL_DIR", str(tmp_path / "portal"))
    monkeypatch.setenv("SPRINTRUNWAY_ADMINS", admins)
    monkeypatch.setenv("SPRINTRUNWAY_TRIALS", trials)
    monkeypatch.delenv("SPRINTRUNWAY_SUPPORT_EMAIL", raising=False)
    monkeypatch.delenv("SPRINTRUNWAY_SMTP_PASSWORD", raising=False)   # tests never send real email
    monkeypatch.delenv("SUPABASE_URL", raising=False)          # always the local test folder, never the live bucket
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    import ai_summary
    monkeypatch.setattr(ai_summary, "load_env", lambda: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    at = AppTest.from_file(APP, default_timeout=60)
    if page:
        at.query_params["page"] = page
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


def test_unknown_email_is_told_and_stopped_when_trials_are_off(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path, "stranger@nowhere.com", trials="0")
    assert not at.exception
    assert any("isn't set up" in m.value for m in at.markdown)
    assert "Decisions needed" not in _html(at)


def test_admin_can_add_a_client(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path, "me@sprintrunway.com", admins="me@sprintrunway.com")
    assert not at.exception
    at.selectbox(key="client").set_value("Manage clients").run()
    labels = {getattr(b, "label", "") for b in at.get("download_button")}
    assert {"Blank template", "Filled-in example"} <= labels
    at.text_input[0].input("Initech")
    at.text_area[0].input("boss@initech.com")
    form_submit = [b for b in at.get("button") if getattr(b, "label", "") == "Save client"]
    assert form_submit, "save button present"
    form_submit[0].click().run()
    assert not at.exception
    assert pt.client_for(pt.LocalStore(tmp_path / "portal"), "boss@initech.com").name == "Initech"


def test_stranger_gets_their_own_trial_page(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path, "jo@newco.com")
    assert not at.exception
    html = _html(at)
    assert "Free trial" in html and "Get your brief" in html
    assert any("3 of 3 uploads left" in c.value for c in at.caption)
    t = pt.client_for(pt.LocalStore(tmp_path / "portal"), "jo@newco.com")
    assert t is not None and t.trial


def test_admin_sees_trials_and_can_convert(monkeypatch, tmp_path):
    pt.start_trial(pt.LocalStore(tmp_path / "portal"), "jo@newco.com")
    at = _app(monkeypatch, tmp_path, "me@sprintrunway.com", admins="me@sprintrunway.com")
    assert "jo@newco.com (trial)" in at.selectbox(key="client").options
    at.selectbox(key="client").set_value("Manage clients").run()
    company = next(t for t in at.text_input if t.label == "Company name" and t.form_id == "convert_trial")
    company.input("NewCo")
    next(b for b in at.get("button") if getattr(b, "label", "") == "Make full client").click().run()
    assert not at.exception
    c = pt.client_for(pt.LocalStore(tmp_path / "portal"), "jo@newco.com")
    assert (c.name, c.trial) == ("NewCo", False)


def test_privacy_page_is_public_and_names_the_contact(monkeypatch, tmp_path):
    at = _app(monkeypatch, tmp_path, "", admins="me@sprintrunway.com", page="privacy")
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "privacy policy" in text.lower() and "contact@meskhenetai.com" in text
    assert "me@sprintrunway.com" not in text          # the admin's own email is never shown publicly
    assert "Decisions needed" not in _html(at)


def test_new_trial_and_upload_send_owner_alerts(monkeypatch, tmp_path):
    import notify
    sent = []
    monkeypatch.setattr(notify, "send", lambda subject, body, background=True: sent.append(subject) or True)
    at = _app(monkeypatch, tmp_path, "jo@newco.com")
    assert not at.exception and sent == ["New Meskhenet AI trial: jo@newco.com"]
    _app(monkeypatch, tmp_path, "jo@newco.com")                 # signing in again doesn't re-alert
    assert len(sent) == 1


def test_dev_user_never_uses_the_live_bucket(monkeypatch, tmp_path):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "sb_secret_not_real")
    called = []
    monkeypatch.setattr(pt, "make_store", lambda: called.append(1))
    monkeypatch.setenv("SPRINTRUNWAY_DEMO", "1")
    monkeypatch.setenv("SPRINTRUNWAY_DEV_USER", "jo@newco.com")
    monkeypatch.setenv("SPRINTRUNWAY_PORTAL_DIR", str(tmp_path / "portal"))
    monkeypatch.setenv("SPRINTRUNWAY_ADMINS", "")
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception and not called
    assert pt.client_for(pt.LocalStore(tmp_path / "portal"), "jo@newco.com") is not None
