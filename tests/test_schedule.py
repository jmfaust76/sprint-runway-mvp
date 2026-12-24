"""Due dates: projected finish, schedule status, points to cut, and example uploads on a trial."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

import ai_summary as ai
import forecast_engine as fe
import portal as pt
import ui
import workbook

DATA = fe.DEFAULT_DATA_DIR
AS_OF = date(2026, 12, 24)


def _with_due(tmp_path, due: dict[str, str], kinds: dict[str, str] | None = None) -> Path:
    """The bundled sample data with target_release_date / deadline_type columns added."""
    d = tmp_path / "in"
    d.mkdir()
    for name in fe.CsvSource.FILES.values():
        (d / name).write_text((DATA / name).read_text())
    b = pd.read_csv(d / "budgets.csv", dtype=str, keep_default_na=False)
    b["target_release_date"] = b["product_id"].map(due).fillna("")
    b["deadline_type"] = b["product_id"].map(lambda pid: (kinds or {}).get(pid, ""))
    b.to_csv(d / "budgets.csv", index=False)
    return d


def _run(path, tmp_path, as_of=AS_OF):
    cfg = fe.ForecastConfig(as_of_date=as_of)
    bundle = fe.load_all(fe.resolve_source(path), cfg)
    return bundle, fe.run_forecast(bundle, cfg, tmp_path / "out")


# ---------------------------------------------------------------- the math
def test_finish_date_is_backlog_over_net_velocity(tmp_path):
    _, r = _run(_with_due(tmp_path, {"PROD-4": "2027-06-30"}), tmp_path)
    p = r.products.set_index("product_id").loc["PROD-4"]
    # Product 4: 95 pts, velocity 36, carryover 15%, rework 8%, 2-week sprints
    nv = 36 * 0.85 * 0.92
    assert p["base_completion_date"] == AS_OF + timedelta(days=int(95 / nv * 14))
    assert p["schedule_status"] == "On track"


def test_late_at_risk_and_on_track(tmp_path):
    due = {"PROD-2": "2027-02-15", "PROD-4": "2027-02-10", "PROD-3": "2027-12-31"}
    _, r = _run(_with_due(tmp_path, due, {"PROD-2": "Hard"}), tmp_path)
    P = r.products.set_index("product_id")
    assert P.loc["PROD-2", "schedule_status"] == "Late"
    assert P.loc["PROD-3", "schedule_status"] == "On track"
    # Product 4 finishes Feb 9 at today's pace and Feb 11 if work slips -> At risk for a Feb 10 due date
    assert P.loc["PROD-4", "base_completion_date"] <= date(2027, 2, 10) < P.loc["PROD-4", "slip_completion_date"]
    assert P.loc["PROD-4", "schedule_status"] == "At risk"
    assert P.loc["PROD-1", "schedule_status"] == "No due date"
    alpha = P.loc["PROD-2"]
    assert alpha["points_to_cut_for_due_date"] > 0 and not alpha["money_runs_out_before_finish"]
    assert any(a.startswith("Leadership: the hard Feb 15 deadline is missed") for a in alpha["actions"])
    assert r.kpis["products_late"] == 1 and r.kpis["products_schedule_at_risk"] == 1
    assert r.kpis["products_with_due_date"] == 3


def test_money_tier_is_unchanged_by_schedule(tmp_path, products):
    _, r = _run(_with_due(tmp_path, {"PROD-3": "2027-01-05"}), tmp_path)   # very late, but well funded
    P = r.products.set_index("product_id")
    assert P.loc["PROD-3", "schedule_status"] == "Late"
    assert P.loc["PROD-3", "risk_tier"] == products.loc["PROD-3", "risk_tier"]


def test_blank_due_date_is_a_data_issue_but_a_missing_column_is_not(tmp_path, bundle):
    b, _ = _run(_with_due(tmp_path, {"PROD-2": "2027-02-15"}), tmp_path)
    blanks = [i for i in b.issues if i.field == "target_release_date"]
    assert sorted(i.product_id for i in blanks) == ["PROD-1", "PROD-3", "PROD-4"]
    assert not [i for i in bundle.issues if i.field in ("target_release_date", "deadline_type")]


def test_bad_deadline_type_is_flagged_not_guessed(tmp_path):
    b, r = _run(_with_due(tmp_path, {"PROD-2": "2027-02-15"}, {"PROD-2": "urgent", "PROD-3": "hard"}),
                tmp_path)
    P = r.products.set_index("product_id")
    assert P.loc["PROD-2", "deadline_type"] is None and P.loc["PROD-3", "deadline_type"] == "Hard"
    assert any(i.field == "deadline_type" and i.product_id == "PROD-2" for i in b.issues)


def test_brief_csv_and_delta_carry_the_schedule(tmp_path):
    path = _with_due(tmp_path, {"PROD-2": "2027-02-15"}, {"PROD-2": "Hard"})
    bundle, r = _run(path, tmp_path)
    md = fe.render_markdown_report(r, bundle)
    assert "**Schedule (Late):**" in md and "2027-02-15 (Hard)" in md and "**Schedule:** 1 late" in md
    t = fe.forecast_table(r)
    assert {"projected_completion_date", "schedule_status", "target_release_date", "deadline_type"} <= set(t.columns)
    fe.write_outputs(r, bundle, tmp_path / "out")
    _, later = _run(path, tmp_path, as_of=AS_OF + timedelta(days=14))     # two weeks on, same inputs
    assert any("finish date +14 days" in line for line in later.delta_summary)


def test_old_snapshot_without_schedule_columns_still_compares(tmp_path, bundle, cfg, result):
    out = tmp_path / "out"
    out.mkdir()
    snap = result.products[["product_id", "remaining_budget", "base_weekly_burn", "risk_tier", "base_unfunded_points"]].copy()
    snap["base_depletion_date"] = result.products["base_depletion_date"].map(fe._fmt_date)
    snap.to_csv(out / fe.SNAPSHOT_FILENAME, index=False)
    r = fe.run_forecast(bundle, cfg, out)
    assert "No material changes." in r.delta_summary


# ---------------------------------------------------------------- Claude facts & dashboard
def test_schedule_facts_only_when_a_due_date_exists(tmp_path):
    _, r = _run(_with_due(tmp_path, {"PROD-2": "2027-02-15"}, {"PROD-2": "Hard"}), tmp_path)
    facts = ai.build_facts(r)
    assert [p["product_id"] for p in facts["products"] if "schedule" in p] == ["PROD-2"]
    alpha = next(p for p in facts["products"] if p["product_id"] == "PROD-2")
    assert alpha["schedule"]["status"] == "Late" and alpha["schedule"]["deadline_type"] == "Hard"
    assert alpha["schedule"]["weeks_late_normal_pace"] >= 1
    assert facts["portfolio"]["schedule"] == {"products_with_due_date": 1, "late": 1, "at_risk_if_work_slips": 0}


def test_scope_decision_never_lands_after_the_due_date(tmp_path):
    _, r = _run(_with_due(tmp_path, {"PROD-2": "2027-02-15"}, {"PROD-2": "Hard"}), tmp_path)
    p2 = r.products.set_index("product_id").loc["PROD-2"]
    scope = next(d for d in fe.product_decisions({**p2, "product_id": "PROD-2"}, AS_OF) if d.kind == "scope")
    assert scope.due == date(2027, 2, 1)                 # its contractor decision is Mar 5, after the due date
    assert "add capacity to meet its hard Feb 15 deadline" in ui.decisions_card(r.products, AS_OF)
    assert ui.finish_sentence(p2).startswith("Late: done Mar 20")


# ---------------------------------------------------------------- workbook + example data
def test_example_upload_is_free_on_a_trial_but_capped(tmp_path):
    store = pt.LocalStore(tmp_path / "portal")
    t = pt.start_trial(store, "jo@newco.com")
    cfg = fe.ForecastConfig(as_of_date=date.today())
    ex = workbook.example_workbook(date.today())
    for _ in range(pt.TRIAL_MAX_EXAMPLE_UPLOADS):
        up = pt.process_upload(store, t, "ex.xlsx", ex, "jo@newco.com", cfg, write_summary=False)
        assert up.is_example
    t = pt.client_for(store, "jo@newco.com")
    assert pt.trial_uploads_left(t) == pt.TRIAL_MAX_UPLOADS and t.trial_example_uploads_used == 3
    with pytest.raises(pt.PortalError, match="example"):
        pt.process_upload(store, t, "ex.xlsx", ex, "jo@newco.com", cfg, write_summary=False)
    assert len(store.uploads(t.client_id)) == pt.TRIAL_MAX_EXAMPLE_UPLOADS
