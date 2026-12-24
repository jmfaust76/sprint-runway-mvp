"""Forecast engine: burn math, scenarios, risk tiers, roll-off flags and export privacy."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

import forecast_engine as fe

PE = date(2027, 3, 31)


# ---------------------------------------------------------------- burn (no timesheets)
def test_weekly_cost_is_allocation_times_rate_times_hours(result):
    mb = result.member_burn
    expected = mb["allocation_pct"] / 100 * mb["blended_hourly_rate"] * mb["weekly_hours"]
    assert (mb["weekly_cost"] - expected).abs().max() < 1e-9


def test_sprint_cost_scales_weekly_cost_by_sprint_length(result):
    mb = result.member_burn
    assert (mb["sprint_cost"] - mb["weekly_cost"] * mb["sprint_length_weeks"]).abs().max() < 1e-9


def test_product_burn_splits_into_fte_and_contractor(products):
    total = products["fte_weekly_burn"] + products["contractor_weekly_burn"]
    assert (total - products["base_weekly_burn"]).abs().max() < 1e-9


# ---------------------------------------------------------------- sample forecast (golden values)
def test_sample_portfolio_kpis(result):
    k = result.kpis
    assert k["total_remaining_budget"] == 1_095_000
    assert k["portfolio_weekly_burn"] == 63_700
    assert k["portfolio_fte_weekly_burn"] == 36_100
    assert k["portfolio_contractor_weekly_burn"] == 27_600
    assert (k["products_at_cliff_risk"], k["products_critical"], k["product_count"]) == (2, 1, 4)


@pytest.mark.parametrize("pid, tier, base, slip", [
    ("PROD-1", "Critical", date(2027, 3, 16), date(2027, 3, 3)),
    ("PROD-2", "Warning", date(2027, 4, 6), date(2027, 3, 20)),
    ("PROD-3", "Healthy", date(2027, 5, 19), date(2027, 4, 24)),
    ("PROD-4", "Healthy", date(2027, 5, 16), date(2027, 4, 22)),
])
def test_sample_product_tiers_and_depletion(products, pid, tier, base, slip):
    p = products.loc[pid]
    assert p["risk_tier"] == tier
    assert p["base_depletion_date"] == base
    assert p["slip_depletion_date"] == slip


def test_products_are_sorted_riskiest_first(result):
    ranks = result.products["tier_rank"].tolist()
    assert ranks == sorted(ranks)


@pytest.mark.parametrize("pid, gap, slip_gap, done, slip_done, schedule", [      # the approved plan's fixture table
    ("PROD-1", -26_529, -62_834, date(2027, 4, 9), date(2027, 5, 1), "Late"),
    ("PROD-2", 16_414, -34_303, date(2027, 3, 20), date(2027, 4, 3), "At risk"),
    ("PROD-3", 141_471, None, date(2027, 2, 17), date(2027, 2, 19), "On track"),
    ("PROD-4", 80_943, None, date(2027, 2, 9), date(2027, 2, 11), "On track"),
])
def test_sample_gaps_and_finish_dates(products, pid, gap, slip_gap, done, slip_done, schedule):
    p = products.loc[pid]
    assert round(p["base_gap_at_period_end"]) == gap
    if slip_gap is not None:
        assert round(p["slip_gap_at_period_end"]) == slip_gap
    assert (p["base_completion_date"], p["slip_completion_date"]) == (done, slip_done)
    assert p["schedule_status"] == schedule


def test_sample_points_and_due_dates(result, products):
    k = result.kpis
    assert (round(k["unfunded_backlog_points"]), round(k["slip_unfunded_backlog_points"])) == (24, 71)
    assert (k["products_late"], k["products_schedule_at_risk"]) == (1, 1)
    assert round(products.loc["PROD-1", "points_to_cut_for_due_date"]) == 25
    assert result.products["display_name"].tolist() == ["Product 1", "Product 2", "Product 3", "Product 4"]


# ---------------------------------------------------------------- one rule for decision dates
def test_sample_decisions_follow_the_one_rule(result):
    got = [(d.due, d.kind, d.names, d.amount and round(d.amount), d.points and round(d.points))
           for d in fe.leadership_decisions(result.products, result.config.as_of_date)]
    assert got == [
        (date(2027, 2, 26), "contractors", ("Product 1",), None, None),
        (date(2027, 2, 26), "scope", ("Product 1",), None, 25),
        (date(2027, 3, 3), "bridge", ("Product 1",), 26_529, None),
        (date(2027, 3, 5), "contractors", ("Product 2",), None, None),
        (date(2027, 3, 20), "contingency", ("Product 2",), 34_303, None),
        (date(2027, 3, 31), "surplus", ("Product 3", "Product 4"), 222_414, None),
    ]


def test_brief_and_actions_use_the_same_decision_dates(result, bundle, products):
    md = fe.render_markdown_report(result, bundle)
    for line in ("**Feb 26:** Product 1: renew, convert or release 3 contractors",
                 "**Feb 26:** Product 1: cut about 25 points or move its Mar 31 due date",
                 "**Mar 3:** Product 1: approve $26,529 to reach Mar 31, or plan a wind-down",
                 "**Mar 31:** Products 3 and 4: keep or move the $222,414 left over"):
        assert line in md
    acts = " ".join(products.loc["PROD-1", "actions"])
    assert "by Mar 3, approve at least $26,529" in acts and "by Feb 26, cut about 25" in acts


def test_two_products_with_one_name_stay_distinguishable():
    b = pd.DataFrame({"product_id": ["A", "B", "C"], "product_name": ["Portal", "portal", ""]})
    assert fe.display_names(b) == {"A": "Portal (A)", "B": "portal (B)", "C": "C"}


# ---------------------------------------------------------------- scenarios
def test_slip_never_outlasts_base_and_optimistic_burns_like_base(products):
    for _, p in products.iterrows():
        assert p["slip_depletion_date"] <= p["base_depletion_date"]
        assert p["optimistic_depletion_date"] == p["base_depletion_date"]


def test_slip_multiplier_raises_weekly_burn(bundle, cfg, tmp_path):
    hot = fe.ForecastConfig(as_of_date=cfg.as_of_date, slip_cost_multiplier=1.5)
    hot_result = fe.run_forecast(bundle, hot, tmp_path)
    assert (hot_result.products["slip_depletion_date"] <= hot_result.products["base_depletion_date"]).all()
    p1 = hot_result.products.set_index("product_id").loc["PROD-1"]
    assert p1["slip_gap_at_period_end"] < p1["base_gap_at_period_end"]


# ---------------------------------------------------------------- risk tiers
@pytest.mark.parametrize("base, slip, tier", [
    (date(2027, 3, 20), date(2027, 3, 10), "Critical"),     # base runs out before period end
    (date(2027, 5, 1), date(2027, 3, 20), "Warning"),        # only the slip case runs out early
    (date(2027, 4, 14), date(2027, 4, 5), "Warning"),         # last day of the 2-week grace period
    (date(2027, 4, 15), date(2027, 4, 5), "Healthy"),         # the day after the grace period
    (None, None, "Healthy"),                                  # never runs out within the horizon
])
def test_classify_cliff_risk(cfg, base, slip, tier):
    assert fe.classify_cliff_risk(base, slip, PE, cfg, has_data=True)[0] == tier


def test_missing_data_is_insufficient_not_guessed(cfg):
    assert fe.classify_cliff_risk(None, None, PE, cfg, has_data=False)[0] == "Insufficient Data"
    assert fe.classify_cliff_risk(date(2027, 3, 1), None, None, cfg, has_data=True)[0] == "Insufficient Data"


# ---------------------------------------------------------------- contractor roll-off
def _roster(*ends: date | None) -> pd.DataFrame:
    return pd.DataFrame([{
        "member_id": f"EMP-{i}", "name": f"Contractor {i}", "role": "Engineer", "product_id": "P1",
        "is_contractor": True, "contract_end_date": end, "weekly_cost": 1000.0,
    } for i, end in enumerate(ends, start=1)])


def test_rolloff_flags_contracts_before_period_end_and_inside_buffer():
    mb = _roster(PE - timedelta(days=10), PE + timedelta(days=10), PE + timedelta(weeks=6), None)
    flagged = fe.flag_contractor_rolloff(mb, "P1", PE, 4000.0, buffer_weeks=4)
    assert [(r["member_id"], r["in_buffer"]) for r in flagged] == [("EMP-1", False), ("EMP-2", True)]
    assert flagged[0]["share_of_burn_pct"] == pytest.approx(25.0)


def test_rolloff_with_no_buffer_only_flags_before_period_end():
    mb = _roster(PE - timedelta(days=1), PE, PE + timedelta(days=3))
    flagged = fe.flag_contractor_rolloff(mb, "P1", PE, 3000.0, buffer_weeks=0)
    assert [r["member_id"] for r in flagged] == ["EMP-1"]


def test_rolloff_on_buffer_end_day_is_flagged():
    mb = _roster(PE + timedelta(weeks=4))
    assert len(fe.flag_contractor_rolloff(mb, "P1", PE, 1000.0, buffer_weeks=4)) == 1


def test_sample_rolloffs_and_decision_dates(products):
    p1 = products.loc["PROD-1"]
    assert [r["member_id"] for r in p1["rolloff"]] == ["EMP-11", "EMP-12", "EMP-03"]
    first = p1["rolloff"][0]["contract_end_date"]
    assert first - fe.ROLLOFF_DECISION_LEAD == date(2027, 2, 26)
    assert any("by Feb 26" in a for a in p1["actions"])
    assert products.loc["PROD-3", "rolloff"] == []        # EMP-08 ends Jun 30, after the grace period


# ---------------------------------------------------------------- exports
def test_exports_use_member_ids_never_names(result, bundle, tmp_path):
    paths = fe.write_outputs(result, bundle, tmp_path)
    text = paths["report"].read_text() + paths["forecast"].read_text()
    names = result.member_burn["name"].dropna().unique()
    assert len(names) > 0
    for name in names:
        assert name not in text, f"export leaks a name: {name}"
    assert "EMP-11" in text


def test_report_includes_a_given_summary_and_omits_it_otherwise(result, bundle):
    with_summary = fe.render_markdown_report(result, bundle, "Product 1 runs out Mar 16.")
    assert "## Executive Summary" in with_summary and "Product 1 runs out Mar 16." in with_summary
    assert "## Executive Summary" not in fe.render_markdown_report(result, bundle)


def test_cli_writes_both_files(tmp_path):
    assert fe.main(["--as-of-date", "2026-12-24", "--output-dir", str(tmp_path)]) == 0
    assert (tmp_path / fe.REPORT_FILENAME).exists() and (tmp_path / fe.FORECAST_FILENAME).exists()


def test_blank_inputs_fail_with_a_clear_message(tmp_path):
    for name, cols in (("budgets.csv", fe.BUDGET_COLUMNS), ("roster_allocations.csv", fe.ROSTER_COLUMNS),
                       ("delivery_metrics.csv", fe.METRICS_COLUMNS)):
        (tmp_path / name).write_text(",".join(cols) + "\n")
    with pytest.raises(fe.InputSourceError):
        fe.load_all(fe.resolve_source(tmp_path))
