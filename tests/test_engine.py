"""Forecast engine: burn math, scenarios, risk tiers, roll-off flags and export privacy."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

import forecast_engine as fe

PE = date(2026, 12, 31)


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
    assert k["total_remaining_budget"] == 705_000
    assert k["portfolio_weekly_burn"] == 63_700
    assert k["portfolio_fte_weekly_burn"] == 36_100
    assert k["portfolio_contractor_weekly_burn"] == 27_600
    assert (k["products_at_cliff_risk"], k["products_critical"], k["product_count"]) == (2, 1, 4)


@pytest.mark.parametrize("pid, tier, base, slip", [
    ("PROD-GAMMA", "Critical", date(2026, 12, 29), date(2026, 12, 23)),
    ("PROD-ALPHA", "Warning", date(2027, 1, 5), date(2026, 12, 28)),
    ("PROD-BETA", "Healthy", date(2027, 3, 8), date(2027, 2, 18)),
    ("PROD-DELTA", "Healthy", date(2027, 3, 18), date(2027, 2, 27)),
])
def test_sample_product_tiers_and_depletion(products, pid, tier, base, slip):
    p = products.loc[pid]
    assert p["risk_tier"] == tier
    assert p["base_depletion_date"] == base
    assert p["slip_depletion_date"] == slip


def test_products_are_sorted_riskiest_first(result):
    ranks = result.products["tier_rank"].tolist()
    assert ranks == sorted(ranks)


# ---------------------------------------------------------------- scenarios
def test_slip_never_outlasts_base_and_optimistic_burns_like_base(products):
    for _, p in products.iterrows():
        assert p["slip_depletion_date"] <= p["base_depletion_date"]
        assert p["optimistic_depletion_date"] == p["base_depletion_date"]


def test_slip_multiplier_raises_weekly_burn(bundle, cfg, tmp_path):
    hot = fe.ForecastConfig(as_of_date=cfg.as_of_date, slip_cost_multiplier=1.5)
    hot_result = fe.run_forecast(bundle, hot, tmp_path)
    assert (hot_result.products["slip_depletion_date"] <= hot_result.products["base_depletion_date"]).all()
    gamma = hot_result.products.set_index("product_id").loc["PROD-GAMMA"]
    assert gamma["slip_gap_at_period_end"] < gamma["base_gap_at_period_end"]


# ---------------------------------------------------------------- risk tiers
@pytest.mark.parametrize("base, slip, tier", [
    (date(2026, 12, 20), date(2026, 12, 10), "Critical"),     # base runs out before period end
    (date(2027, 2, 1), date(2026, 12, 20), "Warning"),        # only the slip case runs out early
    (date(2027, 1, 10), date(2027, 1, 5), "Warning"),         # base runs out inside the 4-week buffer
    (date(2027, 3, 1), date(2027, 2, 15), "Healthy"),         # beyond period end plus buffer
    (None, None, "Healthy"),                                  # never runs out within the horizon
])
def test_classify_cliff_risk(cfg, base, slip, tier):
    assert fe.classify_cliff_risk(base, slip, PE, cfg, has_data=True)[0] == tier


def test_missing_data_is_insufficient_not_guessed(cfg):
    assert fe.classify_cliff_risk(None, None, PE, cfg, has_data=False)[0] == "Insufficient Data"
    assert fe.classify_cliff_risk(date(2026, 12, 1), None, None, cfg, has_data=True)[0] == "Insufficient Data"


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
    gamma = products.loc["PROD-GAMMA"]
    assert [r["member_id"] for r in gamma["rolloff"]] == ["EMP-11", "EMP-12", "EMP-03"]
    first = gamma["rolloff"][0]["contract_end_date"]
    assert first - fe.ROLLOFF_DECISION_LEAD == date(2026, 12, 1)
    assert any("by Dec 01" in a for a in gamma["actions"])
    assert products.loc["PROD-BETA", "rolloff"] == []        # EMP-08 ends Mar 31, after the buffer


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
    with_summary = fe.render_markdown_report(result, bundle, "GAMMA runs out Dec 29.")
    assert "## Executive Summary" in with_summary and "GAMMA runs out Dec 29." in with_summary
    assert "## Executive Summary" not in fe.render_markdown_report(result, bundle)


def test_cli_writes_both_files(tmp_path):
    assert fe.main(["--as-of-date", "2026-11-21", "--output-dir", str(tmp_path)]) == 0
    assert (tmp_path / fe.REPORT_FILENAME).exists() and (tmp_path / fe.FORECAST_FILENAME).exists()


def test_blank_inputs_fail_with_a_clear_message(tmp_path):
    for name, cols in (("budgets.csv", fe.BUDGET_COLUMNS), ("roster_allocations.csv", fe.ROSTER_COLUMNS),
                       ("delivery_metrics.csv", fe.METRICS_COLUMNS)):
        (tmp_path / name).write_text(",".join(cols) + "\n")
    with pytest.raises(fe.InputSourceError):
        fe.load_all(fe.resolve_source(tmp_path))
