"""Dashboard pieces: every panel renders from real results, escapes input text, and handles missing data."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

import forecast_engine as fe
import ui

AS_OF = date(2026, 11, 21)


def test_every_panel_renders_for_the_sample(result):
    P, K = result.products, result.kpis
    colors = ui.product_colors(P)
    html = "".join([
        ui.verdict_panel(P, K, AS_OF, colors),
        ui.timeline_panel(P, AS_OF, date(2027, 1, 28)),
        ui.status_summary(P),
        ui.product_cards(P, AS_OF, 4),
        ui.burn_panel(P, K),
        ui.info_strip(AS_OF, P, None),
    ])
    assert "2 of 4 products may run out of money before Dec 31." in html
    assert "Decide by Dec 1." in html and "Bridge needed: $2,857" in html
    assert "3 GAMMA contractors leave by Dec 18." in html
    assert "<svg" not in html          # st.html strips raw SVG; icons must be <img> data URIs


def test_input_text_is_escaped(result):
    P = result.products.copy()
    P.loc[0, "product_name"] = "<script>alert(1)</script>"
    html = ui.product_cards(P, AS_OF, 4)
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_meter_marks_days_short_of_period_end(result):
    row = {pid: p for pid, p in zip(result.products["product_id"], (p for _, p in result.products.iterrows()))}
    assert ui.CRIT in ui.meter(row["PROD-GAMMA"], AS_OF, 4)      # runs out 2 days before Dec 31
    assert ui.CRIT not in ui.meter(row["PROD-BETA"], AS_OF, 4)


def test_missing_data_product_renders_without_errors(result):
    P = result.products.copy()
    i = P.index[-1]
    for col in ("base_depletion_date", "slip_depletion_date", "period_end"):
        P.at[i, col] = None
    for col in ("remaining_budget", "base_gap_at_period_end", "slip_gap_at_period_end", "base_deliverable_points",
                "contractor_share_pct"):
        P.at[i, col] = float("nan")
    P.at[i, "risk_tier"] = "Insufficient Data"
    P.at[i, "risk_reason"] = "Budget, burn or period_end missing — risk cannot be assessed."
    html = ui.product_cards(P, AS_OF, 4) + ui.status_summary(P) + ui.verdict_panel(P, result.kpis, AS_OF, ui.product_colors(P))
    assert "Not enough data" in html and "No data" in html


def test_runway_chart_names_products_and_stops_at_run_out(result, bundle):
    end = date(2027, 1, 28)
    traj = fe.budget_trajectories(bundle, result, end)
    fig = ui.runway_figure(traj, result.products, ui.product_colors(result.products), AS_OF, end, 4, True)
    names = {t.name for t in fig.data if t.name}
    assert {"GAMMA", "ALPHA", "BETA", "DELTA", "GAMMA if work slips"} <= names
    gamma = next(t for t in fig.data if t.name == "GAMMA")
    assert pd.Timestamp(gamma.x[-1]).date() == date(2026, 12, 29) and gamma.y[-1] == 0


def test_overdue_decisions_are_called_out(result):
    late = AS_OF + timedelta(days=12)                   # after GAMMA's Dec 1 decision date
    assert "overdue" in ui.timeline_panel(result.products, late, date(2027, 1, 28))


def test_leadership_view_is_plain_and_grounded(result):
    P, K = result.products, result.kpis
    html = ui.leadership_top(P, K, AS_OF) + ui.decisions_panel(P, AS_OF) + ui.product_rows(P)
    assert "2 of 4 products may run out of money before Dec 31." in html
    assert "By Dec 1" in html and "Renew, convert or release 3 contractors on GAMMA" in html
    assert "Approve $2,857 to keep GAMMA running" in html
    assert "Set aside $7,486 for ALPHA in case work slips." in html
    assert "Runs out 2 days before Dec 31. Needs $2,857 more" in html
    assert "On track, with $195,143 left at Dec 31." in html
    assert "<svg" not in html


def test_decisions_come_soonest_first_and_flag_overdue(result):
    decs = ui.decisions(result.products, AS_OF)
    dates = [d for d, _ in decs if d is not None]
    assert dates == sorted(dates) and dates[0] == date(2026, 12, 1)
    assert "Overdue" in ui.decisions_panel(result.products, date(2026, 12, 10))


def test_light_is_the_default_theme_and_dark_swaps_every_token():
    try:
        assert ui.use_theme(None) == "light" and ui.use_theme("bogus") == "light"
        light = ui.css()
        assert "#F7F6F2" in light and ui.INK == "#12151C"
        assert ui.use_theme("dark") == "dark"
        dark = ui.css()
        assert "#0E1014" in dark and "#F7F6F2" not in dark and ui.INK == "#F5F3EE"
        assert ui.TIER_COLOR["Insufficient Data"] == ui.NODATA
    finally:
        ui.use_theme("light")


def test_brand_shows_the_logo_and_new_name():
    html = ui.brand()
    assert "Meskhenet <b>AI</b>" in html and "data:image/png;base64," in html
    assert "SprintRunway" not in html


def test_footer_shows_site_email_and_privacy():
    html = ui.footer()
    assert "mailto:contact@meskhenetai.com" in html and "https://meskhenetai.com" in html and "?page=privacy" in html
