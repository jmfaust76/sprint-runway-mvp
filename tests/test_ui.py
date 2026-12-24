"""Dashboard pieces: every panel renders from real results, escapes input text, and handles missing data."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

import forecast_engine as fe
import ui
from conftest import AS_OF

CHART_END = date(2027, 4, 21)


def everything(P, K, as_of=AS_OF) -> str:
    return "".join([ui.status_line("Sample Business (example data)", as_of, P), ui.hero(P, K, as_of), ui.kpi_cards(P, K),
                    ui.chart_head(), ui.decisions_card(P, as_of), ui.finish_timeline(P, as_of, ui.product_colors(P)),
                    ui.products_table(P, K), ui.cta(), *[ui.product_facts(p) for _, p in P.iterrows()]])


def test_top_of_the_dashboard_says_what_the_plan_says(result):
    P, K = result.products, result.kpis
    html = everything(P, K)
    for text in ("Sample Business (example data)", "As of Dec 24, 2026", "Budget period: Q1 2027, ends Mar 31", "4 products",
                 "2 of 4 products may run out of money before Mar 31.",
                 "Product 1 runs out first, on Mar 16, and would finish its work after its Mar 31 due date. "
                 "The first decision is due Feb 26.",
                 "$1,095,000", "$63,700", "43% on contractors", "1 critical, 1 warning", "24 pts",
                 "of 530 left; 71 if work slips", "1 late, 1 at risk"):
        assert text in html, text
    assert "<svg" not in html          # st.html strips raw SVG; drawings must be <img> data URIs


def test_dashboard_copy_is_plain_words_without_codes_or_long_dashes(result):
    html = everything(result.products, result.kpis)
    for word in ("EMP-", "PROD-", "\u2014", "\u2013", "Base case", "Slip case", "Deplet", "deplet", "Cliff", "cliff", "Burn", "burn ",
                 "False Velocity"):
        assert word not in html, word


def test_decisions_are_dated_soonest_first(result):
    html = ui.decisions_card(result.products, AS_OF)
    lines = ["Product 1: renew, convert or release 3 contractors", "Product 1: cut about 25 points or move its Mar 31 due date",
             "Product 1: approve $26,529 to reach Mar 31, or plan a wind-down", "Product 2: renew, convert or release 3 contractors",
             "Product 2: set aside $34,303 in case work slips", "Products 3 and 4: keep or move the $222,414 left over"]
    places = [html.index(x) for x in lines]
    assert places == sorted(places)
    assert "Overdue" not in html and "Overdue" in ui.decisions_card(result.products, date(2027, 2, 27))


def test_finish_sentences(products):
    assert [ui.finish_sentence(products.loc[f"PROD-{i}"]) for i in (1, 2, 3, 4)] == [
        "Late: done Apr 9, 9 days after its Mar 31 due date. May 1 if work slips.",
        "At risk: done Mar 20, on time. Apr 3 (late) if work slips.",
        "On track: done Feb 17, 26 days before its Mar 15 due date.",
        "On track: done Feb 9, 17 days before its Feb 26 due date."]
    p = products.loc["PROD-1"].copy()
    p["target_release_date"], p["schedule_status"] = None, "No due date"
    assert ui.finish_sentence(p) == "No due date: done Apr 9 at today\u2019s pace, May 1 if work slips."
    p["base_completion_date"] = None
    assert "Can\u2019t estimate" in ui.finish_sentence(p)


def test_timeline_shows_run_out_only_for_products_at_risk(result):
    html = ui.finish_timeline(result.products, AS_OF, ui.product_colors(result.products))
    assert "money runs out Mar 16" in html and "money runs out Apr 6" in html
    assert html.count("money runs out") == 2


def test_products_table_rows_and_totals(result):
    html = ui.products_table(result.products, result.kpis)
    for text in ("(May 1 if slips)", "(Apr 3 if slips)", "3 by Mar 19", "None before Mar 31", "5 people", "2 due dates at risk",
                 "On track", 'href="#product-0"'):
        assert text in html, text


def test_input_text_is_escaped(result):
    P = result.products.copy()
    P.loc[0, "display_name"] = "<script>alert(1)</script>"
    html = everything(P, result.kpis)
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_missing_data_product_renders_without_errors(result):
    P = result.products.copy()
    i = P.index[-1]
    for col in ("base_depletion_date", "slip_depletion_date", "period_end", "base_completion_date", "slip_completion_date",
                "target_release_date"):
        P.at[i, col] = None
    for col in ("remaining_budget", "base_gap_at_period_end", "slip_gap_at_period_end", "base_deliverable_points",
                "contractor_share_pct", "remaining_backlog_points"):
        P.at[i, col] = float("nan")
    P.at[i, "risk_tier"], P.at[i, "schedule_status"] = "Insufficient Data", "No due date"
    html = everything(P, result.kpis)
    assert "No data" in html and "Not known" in html and "None set" in html and "nan" not in html.lower()


def test_no_due_dates_at_all_is_said_plainly(result):
    P, K = result.products.copy(), {**result.kpis, "products_with_due_date": 0, "products_late": 0, "products_schedule_at_risk": 0}
    P["target_release_date"], P["schedule_status"] = None, "No due date"
    html = everything(P, K)
    assert "Not set" in html and "Add due dates" in html


def test_chart_stops_at_run_out_and_says_money(result, bundle):
    traj = fe.budget_trajectories(bundle, result, CHART_END)
    fig = ui.runway_figure(traj, result.products, ui.product_colors(result.products), AS_OF, CHART_END, 2)
    assert {t.name for t in fig.data if t.name} == {"Product 1", "Product 2", "Product 3", "Product 4"}      # today's pace only
    p1 = next(t for t in fig.data if t.name == "Product 1")
    assert pd.Timestamp(p1.x[-1]).date() == date(2027, 3, 16) and p1.y[-1] == 0
    notes = " ".join(a.text for a in fig.layout.annotations)
    assert "Money runs out Mar 16" in notes and "Runs out Apr 6" in notes and "Mar 31 budget ends" in notes
    assert "2-week" in notes and "Due" not in notes


@pytest.mark.parametrize("start, end, label", [
    (date(2027, 1, 1), date(2027, 3, 31), "Q1 2027"), (date(2026, 10, 1), date(2026, 12, 31), "Q4 2026"),
    (date(2027, 1, 1), date(2027, 6, 30), ""), (None, date(2027, 3, 31), ""), (date(2027, 2, 1), date(2027, 4, 30), "")])
def test_quarter_is_named_only_for_a_real_quarter(start, end, label):
    assert ui._quarter(start, end) == label


def test_one_far_off_finish_does_not_squash_the_timeline(result):
    P = result.products.copy()
    P.at[0, "slip_completion_date"] = AS_OF + timedelta(days=4000)
    html = ui.finish_timeline(P, AS_OF, ui.product_colors(P))
    assert "2037" not in html and html.count("width: 1px") <= 4 * 8


def test_light_is_the_default_theme_and_dark_swaps_every_token():
    try:
        assert ui.use_theme(None) == "light" and ui.use_theme("bogus") == "light"
        light = ui.css()
        assert "#F7F6F2" in light and ui.INK == "#12151C"
        assert ui.use_theme("dark") == "dark"
        dark = ui.css()
        assert "#0E1014" in dark and "#F7F6F2" not in dark and ui.INK == "#F5F3EE"
        assert set(ui.PALETTES["light"]) == set(ui.PALETTES["dark"])
    finally:
        ui.use_theme("light")


def test_brand_shows_the_logo_and_new_name():
    html = ui.brand()
    assert "Meskhenet <b>AI</b>" in html and "data:image/png;base64," in html
    assert "SprintRunway" not in html


def test_footer_shows_site_email_and_privacy():
    html = ui.footer()
    assert "mailto:contact@meskhenetai.com" in html and "https://meskhenetai.com" in html and "?page=privacy" in html
