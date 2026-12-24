"""A blank or unreadable cost makes a product's spending unknown. It must never look safer than it is."""

from __future__ import annotations

import csv
import shutil

import pandas as pd
import pytest

import ai_summary as ai
import forecast_engine as fe
import ui
from conftest import AS_OF

CFG = fe.ForecastConfig(as_of_date=AS_OF)


def _run(tmp_path, blanks: dict[str, dict[str, str]]):
    """The sample data with some roster cells changed: {member_id: {column: value}}."""
    folder = tmp_path / "in"
    folder.mkdir()
    for name in fe.CsvSource.FILES.values():
        shutil.copy(fe.DEFAULT_DATA_DIR / name, folder)
    path = folder / "roster_allocations.csv"
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r.update(blanks.get(r["member_id"], {}))
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    bundle = fe.load_all(folder, CFG)
    return bundle, fe.run_forecast(bundle, CFG, tmp_path)


@pytest.mark.parametrize("change", [{"blended_hourly_rate": ""}, {"blended_hourly_rate": "TBD"}, {"allocation_pct": ""}])
def test_missing_cost_means_insufficient_data_not_healthy(tmp_path, result, change):
    _, r = _run(tmp_path, {"EMP-01": change})                    # used to turn Product 2 from Warning into Healthy
    P = r.products.set_index("product_id")
    p2 = P.loc["PROD-2"]
    assert p2["risk_tier"] == "Insufficient Data" and "EMP-01" in p2["risk_reason"]
    for col in ("base_weekly_burn", "contractor_share_pct", "base_gap_at_period_end", "base_unfunded_points"):
        assert pd.isna(p2[col]), col
    assert pd.isna(p2["base_depletion_date"]) and pd.isna(p2["slip_depletion_date"])
    assert p2["base_completion_date"] == result.products.set_index("product_id").loc["PROD-2", "base_completion_date"]
    assert "fill in the missing hourly rate" in p2["actions"][0]
    others = result.products.set_index("product_id").drop("PROD-2")
    assert (P.loc[others.index, "risk_tier"] == others["risk_tier"]).all()
    assert r.kpis["portfolio_weekly_burn"] == 63_700 - 18_300


def test_a_person_split_across_products_affects_both(tmp_path):
    _, r = _run(tmp_path, {"EMP-03": {"blended_hourly_rate": ""}})
    tiers = r.products.set_index("product_id")["risk_tier"]
    assert tiers["PROD-1"] == tiers["PROD-2"] == "Insufficient Data" and tiers["PROD-3"] == "Healthy"


def test_known_costs_that_already_overrun_are_said(tmp_path):
    _, r = _run(tmp_path, {"EMP-05": {"blended_hourly_rate": ""}})
    p1 = r.products.set_index("product_id").loc["PROD-1"]
    spare = 155_000 - 11_000 / 7 * 97                             # what the known costs leave by Mar 31
    assert p1["risk_tier"] == "Insufficient Data"
    assert ("already use up the money" in p1["risk_reason"]) == (spare <= 0)
    _, r = _run_cut_budget(tmp_path)
    assert "already use up the money" in r.products.set_index("product_id").loc["PROD-1", "risk_reason"]


def _run_cut_budget(tmp_path):
    folder = tmp_path / "in"
    b = pd.read_csv(folder / "budgets.csv", dtype=str, keep_default_na=False)
    b.loc[b["product_id"] == "PROD-1", "remaining_budget"] = "100000"
    b.to_csv(folder / "budgets.csv", index=False)
    bundle = fe.load_all(folder, CFG)
    return bundle, fe.run_forecast(bundle, CFG, tmp_path)


def test_dashboard_brief_and_facts_say_what_is_left_out(tmp_path):
    bundle, r = _run(tmp_path, {"EMP-01": {"blended_hourly_rate": ""}})
    P = r.products
    top = ui.hero(P, r.kpis, AS_OF) + ui.kpi_cards(P, r.kpis)
    assert "1 of 4 products may run out of money" in top
    assert "Product 2 can\u2019t be checked until missing numbers are filled in." in top
    assert "1 product not counted" in top and "1 missing data" in top and "of 385 left" in top
    row = ui.products_table(P, r.kpis).split("Product 2")[1].split("</tr>")[0]
    assert "No data" in row and "Not known" in row and "$0" not in row
    everything = top + ui.products_table(P, r.kpis) + "".join(ui.product_facts(p) for _, p in P.iterrows())
    assert "nan" not in everything.lower()
    report = fe.render_markdown_report(r, bundle)
    assert "**Not counted in spending or uncovered work:** Product 2." in report and "nan" not in report.lower()
    assert ai.build_facts(r)["products_not_counted_in_spending_because_costs_are_missing"] == ["Product 2"]
    end = P["period_end"].iloc[0]
    assert "PROD-2" not in set(fe.budget_trajectories(bundle, r, end)["product_id"])      # no misleading line


def test_everything_missing_still_renders(tmp_path):
    ids = [f"EMP-{i:02d}" for i in range(1, 16)]
    bundle, r = _run(tmp_path, {i: {"blended_hourly_rate": ""} for i in ids})
    html = ui.hero(r.products, r.kpis, AS_OF) + ui.kpi_cards(r.products, r.kpis)
    assert "4 of 4 products can\u2019t be checked" in html and html.count("Not known") == 2 and "$0" not in html
    end = r.products["period_end"].iloc[0]
    ui.runway_figure(fe.budget_trajectories(bundle, r, end), r.products, ui.product_colors(r.products), AS_OF, end, 2)
    fe.render_markdown_report(r, bundle)


def test_complete_data_is_unchanged(result):
    assert (result.products["risk_tier"] != "Insufficient Data").all()
    assert fe.uncounted_products(result.products) == []
