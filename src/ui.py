"""Meskhenet AI look and feel (brand rules in mybrand.md): the dashboard's CSS plus the small HTML pieces and the runway chart.

Presentation only. Every value shown comes from the forecast_engine results that app.py passes in;
nothing here forecasts, and missing values are shown as missing, never filled in.
Text that comes from input files is always HTML-escaped before it is placed in markup.
"""

from __future__ import annotations

import base64
import math
from datetime import date, datetime, timedelta
from html import escape

import pandas as pd
import plotly.graph_objects as go

import forecast_engine as fe

# --------------------------------------------------------------------------------------
# Tokens: Meskhenet AI brand (mybrand.md). Light is the default; use_theme() swaps in the dark set.
# --------------------------------------------------------------------------------------
# Brand constants (same in both modes)
CHAMPAGNE, BURNISHED, BRONZE = "#E6C67A", "#C89D46", "#8A6522"
SAPPHIRE, LAPIS, CYAN = "#1D56E8", "#0E2E7A", "#38BDF8"
CRIT, WARN, GOOD = "#EF4444", "#F59E0B", "#10B981"
TIER_LABEL = {"Critical": "Critical", "Warning": "Warning", "Healthy": "Healthy", "Insufficient Data": "No data"}
TIERS = ("Critical", "Warning", "Healthy", "Insufficient Data")
FONT = "Inter, -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
HEAD_FONT = "'Space Grotesk', Inter, -apple-system, sans-serif"
MARK_FONT = "Cinzel, 'Times New Roman', serif"
CONTACT_EMAIL = "contact@meskhenetai.com"     # public business address
SITE_URL = "https://meskhenetai.com"

PALETTES: dict[str, dict] = {
    "light": dict(
        MODE="light",
        INK="#12151C", INK2="#5A6270", PAGE="#F7F6F2", SURFACE="#FFFFFF", LINE="#E5E2D9", CARD_LINE="#E5E2D9",
        GOLD_LINE="rgba(138, 101, 34, 0.35)", GOLD_TEXT=BRONZE,
        ACCENT=SAPPHIRE, ACCENT_TEXT=SAPPHIRE, ACCENT_SOFT="#EDF2FD",
        BLUE=SAPPHIRE, FTE=LAPIS, CONTRACTOR=BURNISHED, COVERED_AFTER="#A9BEF5",
        GRID="#E5E2D9", AXIS="#B9B3A5", BAND="#FDF6E3", PERIOD_LINE=SAPPHIRE,
        WARN_LINE=WARN, NODATA="#7C6FE0", CRIT_TEXT="#DC2626",
        HEALTHY_LINES=["#10B981", "#047857", "#3F9E2E", "#065F46"],   # every line is also labeled by name
        SOFT={"Critical": "#FDECEC", "Warning": "#FEF3DC", "Healthy": "#E3F6EF", "Insufficient Data": "#EFEDFB"},
        SHADOW="0 1px 2px rgba(18, 21, 28, 0.04), 0 8px 24px rgba(18, 21, 28, 0.05)",
        GLASS="none", NAME_BG="rgba(255, 255, 255, 0.7)", QUIET="#F1EEE6", HEAD_BG="#FBFAF7", PILL_BG="#E8EEFD", PILL_TEXT=LAPIS,
        BTN_BG="#12151C", BTN_TEXT="#FFFFFF", CTA_LINE="#12151C",
        # per status: row tint, text on the tint or card, chip background, chip text (all 4.5:1 or better)
        TONE={"Critical": ("#FEF2F2", "#B91C1C", "#FEE2E2", "#991B1B"), "Warning": ("#FFFBEB", "#B45309", "#FEF3C7", "#92400E"),
              "Healthy": ("#ECFDF5", "#047857", "#D1FAE5", "#065F46"), "Insufficient Data": ("#EFEDFB", "#5A4FC0", "#EFEDFB", "#4B41A8")},
    ),
    "dark": dict(
        MODE="dark",
        INK="#F5F3EE", INK2="#9CA3AF", PAGE="#0E1014", SURFACE="#161920", LINE="rgba(200, 157, 70, 0.22)",
        CARD_LINE="rgba(200, 157, 70, 0.22)", GOLD_LINE="rgba(200, 157, 70, 0.30)", GOLD_TEXT=CHAMPAGNE,
        ACCENT="#3B6EF0", ACCENT_TEXT="#8AAEFF", ACCENT_SOFT="rgba(29, 86, 232, 0.16)",
        BLUE="#3B6EF0", FTE="#3B6EF0", CONTRACTOR=BURNISHED, COVERED_AFTER="#2A3F7A",
        GRID="#262A33", AXIS="#3A3F4A", BAND="rgba(200, 157, 70, 0.10)", PERIOD_LINE="#8AAEFF",
        WARN_LINE=WARN, NODATA="#9D93F0", CRIT_TEXT=CRIT,
        HEALTHY_LINES=["#10B981", "#34D399", "#6EE7B7", "#059669"],
        SOFT={"Critical": "rgba(239, 68, 68, 0.16)", "Warning": "rgba(245, 158, 11, 0.16)",
              "Healthy": "rgba(16, 185, 129, 0.16)", "Insufficient Data": "rgba(157, 147, 240, 0.18)"},
        SHADOW="0 1px 2px rgba(0, 0, 0, 0.30)",
        GLASS="linear-gradient(180deg, rgba(29, 86, 232, 0.07), rgba(29, 86, 232, 0) 120px)",
        NAME_BG="rgba(22, 25, 32, 0.7)", QUIET="#20242D", HEAD_BG="#1B1F27", PILL_BG="rgba(29, 86, 232, 0.22)", PILL_TEXT="#B9CCFF",
        BTN_BG=CHAMPAGNE, BTN_TEXT="#12151C", CTA_LINE="rgba(200, 157, 70, 0.40)",
        TONE={"Critical": ("rgba(239, 68, 68, 0.13)", "#FCA5A5", "rgba(239, 68, 68, 0.20)", "#FCA5A5"),
              "Warning": ("rgba(245, 158, 11, 0.12)", "#FCD34D", "rgba(245, 158, 11, 0.20)", "#FCD34D"),
              "Healthy": ("rgba(16, 185, 129, 0.12)", "#6EE7B7", "rgba(16, 185, 129, 0.20)", "#6EE7B7"),
              "Insufficient Data": ("rgba(157, 147, 240, 0.14)", "#C4BDF7", "rgba(157, 147, 240, 0.22)", "#C4BDF7")},
    ),
}
THEME_MODES = tuple(PALETTES)


def use_theme(mode: str | None) -> str:
    """Point every color token at the light (default) or dark palette. Returns the mode used."""
    mode = mode if mode in PALETTES else "light"
    globals().update(PALETTES[mode])
    globals()["TIER_COLOR"] = {"Critical": CRIT, "Warning": WARN, "Healthy": GOOD, "Insufficient Data": PALETTES[mode]["NODATA"]}
    return mode


use_theme("light")


def css() -> str:
    """The dashboard's CSS for the current theme (call use_theme first)."""
    return f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Cinzel:wght@600&display=swap');
/* ---------- app chrome ---------- */
header[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"], footer {{ display: none !important; }}
[data-testid="stMainBlockContainer"] {{ max-width: 1344px; padding: 0 32px 48px; }}
.stApp {{ -webkit-font-smoothing: antialiased; font-variant-numeric: tabular-nums; }}
.st-key-sr-theme-js {{ display: none; }}

.st-key-sr-topbar {{
  padding: 10px 0; margin-bottom: 4px;
  background: {PAGE}; box-shadow: 0 0 0 100vmax {PAGE}, 0 1px 0 100vmax {GOLD_LINE}; clip-path: inset(0 -100vmax -1px);
}}
.st-key-sr-topbar .st-key-nav {{ margin-left: auto; }}
.st-key-nav button {{ border: 0 !important; background: transparent !important; color: {INK2} !important; padding: 10px 14px; border-radius: 6px !important; }}
.st-key-nav button p {{ font-size: 14px; }}
.st-key-nav button[aria-checked="true"], .st-key-nav button[kind="segmented_controlActive"] {{ background: {QUIET} !important; color: {INK} !important; }}
.st-key-nav button[aria-checked="true"] p, .st-key-nav button[kind="segmented_controlActive"] p {{ font-weight: 600; }}
.sr-try {{ display: inline-block; padding: 10px 16px; border-radius: 6px; background: {BTN_BG}; color: {BTN_TEXT} !important; font-size: 14px; font-weight: 600; text-decoration: none !important; white-space: nowrap; }}
.sr-brand {{ display: flex; align-items: center; gap: 10px; white-space: nowrap; }}
.sr-logo {{ display: block; height: 34px; width: auto; }}
.sr-wordmark {{ font-family: {MARK_FONT}; font-size: 19px; font-weight: 600; letter-spacing: 0.04em; color: {INK}; }}
.sr-wordmark b {{ font-weight: 600; color: {GOLD_TEXT}; }}
[data-testid="stExpander"] details {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; }}
div[class*="st-key-sr-panel"] [data-testid="stMarkdownContainer"] li {{ margin-bottom: 2px; }}

/* ---------- panels ---------- */
div[class*="st-key-sr-panel"] {{
  background: {GLASS}, {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 20px; box-sizing: border-box;
}}
.st-key-sr-panel-summary [data-testid="stMarkdownContainer"] p,
.st-key-sr-panel-summary [data-testid="stMarkdownContainer"] li {{ font-size: 16px; line-height: 1.5; max-width: 80ch; }}
.sr-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px 12px; flex-wrap: wrap; }}
.sr-h2 {{ margin: 0; font-family: {HEAD_FONT}; font-size: 20px; line-height: 1.2; font-weight: 600; letter-spacing: -0.01em; color: {INK}; }}
.sr-muted {{ font-size: 13px; color: {INK2}; }}
.sr-cap {{ font-size: 12px; line-height: 1.35; color: {INK2}; }}

/* status line, headline, key numbers */
.sr-status {{ display: flex; flex-wrap: wrap; align-items: center; gap: 10px 20px; padding-top: 14px; font-size: 14px; color: {INK2}; }}
.sr-status .sr-pill {{ padding: 6px 10px; border-radius: 6px; background: {PILL_BG}; color: {PILL_TEXT}; font-weight: 600; }}
.sr-h1 {{ margin: 8px 0 0; padding: 0; font-family: {HEAD_FONT}; font-size: 40px; line-height: 1.15; font-weight: 700; letter-spacing: -0.01em; color: {INK}; text-wrap: balance; }}
.sr-support {{ margin: 8px 0 18px; font-size: 17px; line-height: 1.5; color: {INK2}; }}
.sr-kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 8px; }}
.sr-kpi {{ min-width: 0; background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 18px 20px; display: flex; flex-direction: column; gap: 6px; font-size: 13px; color: {INK2}; }}
.sr-kpi b {{ font-size: 30px; line-height: 1.2; font-weight: 700; color: {INK}; }}
.sr-kpi b.sr-bad {{ color: {TONE["Critical"][1]}; }}
.sr-chartnote {{ margin: 10px 0 0; padding: 8px 12px; border-radius: 6px; background: {QUIET}; font-size: 13px; line-height: 1.45; color: {INK}; }}
abbr[title] {{ text-decoration: underline dotted; text-underline-offset: 3px; cursor: help; }}

/* decisions */
.sr-decisions {{ margin: 12px 0 0; padding: 0 !important; list-style: none; display: flex; flex-direction: column; gap: 10px; }}
.sr-decisions li {{ margin: 0 !important; display: flex; gap: 12px; padding: 12px; border-radius: 6px; font-size: 14px; line-height: 1.45; color: {INK}; }}
.sr-decisions b {{ flex: 0 0 56px; font-weight: 700; }}

/* when will the work be done */
.sr-explain {{ margin: 8px 0 0; font-size: 13px; line-height: 1.45; color: {INK2}; }}
.sr-legend {{ display: flex; flex-wrap: wrap; gap: 8px 20px; margin-top: 12px; font-size: 13px; color: {INK}; }}
.sr-legend span {{ display: inline-flex; align-items: center; gap: 6px; }}
.sr-fin {{ margin-top: 14px; padding-right: 26px; }}
.sr-fin-row {{ display: grid; grid-template-columns: 140px minmax(0, 1fr); }}
.sr-fin-name {{ align-self: center; font-size: 14px; font-weight: 600; color: {INK}; }}
.sr-fin-lane {{ position: relative; min-height: 78px; padding: 10px 0 38px 10px; box-sizing: border-box; font-size: 12px; font-weight: 600; line-height: 1.35; }}
.sr-fin-lane > span {{ position: absolute; white-space: nowrap; }}
.sr-fin-say {{ position: relative; z-index: 2; }}
.sr-fin-say span {{ background: {SURFACE}; box-decoration-break: clone; -webkit-box-decoration-break: clone; }}
.sr-fin-axis {{ position: relative; height: 22px; border-top: 1px solid {AXIS}; font-size: 12px; color: {INK2}; }}
.sr-fin-axis span {{ position: absolute; top: 5px; transform: translateX(-50%); white-space: nowrap; }}
.sr-fin-top {{ position: relative; height: 18px; font-size: 12px; font-weight: 600; color: {PERIOD_LINE}; }}
.sr-fin-top span {{ position: absolute; transform: translateX(-50%); white-space: nowrap; }}

/* all products */
.sr-tablewrap {{ overflow-x: auto; }}
.sr-table {{ width: 100%; min-width: 1000px; border-collapse: separate !important; border-spacing: 0; overflow: clip; border: 1px solid {LINE} !important; border-radius: 8px; background: {SURFACE}; color: {INK}; }}
.sr-table th, .sr-table td {{ border: 0 !important; border-bottom: 1px solid {LINE} !important; padding: 14px 16px !important; text-align: left; font-size: 14px; font-weight: 400; vertical-align: middle; }}
.sr-table thead th {{ font-size: 12px; font-weight: 600; color: {INK2}; background: {HEAD_BG}; }}
.sr-table tbody th {{ font-weight: 600; }}
.sr-table tbody th a {{ color: {INK}; text-decoration: underline; text-decoration-color: {GOLD_LINE}; text-underline-offset: 4px; }}
.sr-table tbody tr:hover {{ background: {HEAD_BG}; }}
.sr-table .sr-num {{ text-align: right; }}
.sr-table tfoot th, .sr-table tfoot td {{ border-bottom: 0 !important; background: {HEAD_BG}; }}
.sr-table tfoot th, .sr-table tfoot .sr-num {{ font-weight: 700; }}
.sr-due {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.sr-tag {{ display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }}

/* product sections */
.sr-facts {{ margin: 0; padding: 0 !important; display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px 20px; }}
.sr-facts dt {{ font-size: 12px; font-weight: 400; color: {INK2}; }}
.sr-facts dd {{ margin: 1px 0 0; font-size: 16px; font-weight: 600; color: {INK}; }}
.sr-facts small {{ display: block; font-size: 12px; font-weight: 400; color: {INK2}; }}
.sr-chip {{ display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 6px; font-size: 13px; font-weight: 600; color: {INK}; white-space: nowrap; }}

/* call to action */
.st-key-sr-cta {{ background: {"#161920" if MODE == "dark" else "#12151C"}; border: 1px solid {CTA_LINE}; border-radius: 8px; padding: 28px 32px; box-sizing: border-box; }}
.sr-cta h2 {{ margin: 0; padding: 0; font-family: {HEAD_FONT}; font-size: 24px; font-weight: 600; color: #F5F3EE; }}
.sr-cta p {{ margin: 8px 0 0; font-size: 15px; line-height: 1.5; color: #C9CDD4; max-width: 74ch; }}
.st-key-sr-cta button {{ padding: 12px 18px; min-height: 0; }}
.st-key-sr-cta button p {{ font-size: 15px; font-weight: 600; }}
.st-key-sr-cta [data-testid="stDownloadButton"] button {{ background: {CHAMPAGNE}; border-color: {CHAMPAGNE}; color: #12151C; }}
.st-key-sr-cta [data-testid="stButton"] button {{ background: transparent; border: 1px solid #5A6270; color: #F5F3EE; }}
.st-key-sr-cta button:hover {{ filter: brightness(1.08); }}

/* footer */
.sr-footer {{ margin-top: 32px; padding-top: 16px; border-top: 1px solid {GOLD_LINE}; display: flex; flex-wrap: wrap; gap: 6px 20px; font-size: 13px; color: {INK2}; }}
.sr-footer a {{ color: {INK2}; }}
.sr-footer a:hover {{ color: {GOLD_TEXT}; }}

/* ---------- phones ---------- */
@media (max-width: 640px) {{
  [data-testid="stMainBlockContainer"] {{ padding: 0 16px 32px; }}
  .st-key-sr-topbar .st-key-client {{ order: 3; flex: 1 0 100%; width: 100% !important; max-width: none !important; }}
  .st-key-sr-topbar .st-key-write_reports {{ display: none; }}
  .st-key-sr-topbar .st-key-nav {{ order: 2; flex: 1 0 100%; margin-left: 0; }}
  .sr-try {{ display: none !important; }}
  .st-key-sr-topbar {{ position: relative; padding-right: 40px; }}
  .st-key-sr-topbar .st-key-theme_switch {{ position: absolute; top: 12px; right: 0; width: auto !important; }}
  .sr-logo {{ height: 28px; }}
  .sr-wordmark {{ font-size: 16px; }}
  div[class*="st-key-sr-panel"] {{ padding: 16px; }}
  .sr-status {{ gap: 6px 14px; font-size: 13px; }}
  .sr-h1 {{ font-size: 28px; }}
  .sr-support {{ font-size: 15px; }}
  .sr-kpis {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }}
  .sr-kpi {{ padding: 14px; }}
  .sr-kpi b {{ font-size: 22px; }}
  .sr-kpi:first-child {{ grid-column: 1 / -1; }}
  .sr-hide-sm {{ display: none; }}
  .sr-fin {{ padding-right: 14px; }}
  .sr-fin-row {{ grid-template-columns: minmax(0, 1fr); }}
  .sr-fin-row > .sr-fin-name {{ padding-top: 10px; }}
  .sr-fin-lane {{ padding-left: 0; padding-top: 2px; }}
  .st-key-sr-cta {{ padding: 20px; }}
}}
</style>
"""


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def svg_img(body: str, w: float, h: float, view: str, style: str = "") -> str:
    """An SVG drawing as an <img> data URI: st.html's sanitizer removes raw <svg> markup."""
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{view}">{body}</svg>'
    data = base64.b64encode(svg.encode()).decode()
    return (f'<img src="data:image/svg+xml;base64,{data}" width="{w}" height="{h}" alt="" aria-hidden="true" '
            f'style="flex: none; display: block;{style}">')


def as_date(x) -> date | None:
    """A real date, or None for missing values (None, NaN, NaT)."""
    if x is None:
        return None
    if isinstance(x, pd.Timestamp):
        return None if pd.isna(x) else x.date()
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return None


def num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def md(d: date | None) -> str:
    return f"{d:%b} {d.day}" if d else "n/a"


def mdy(d: date | None) -> str:
    return f"{d:%b} {d.day}, {d.year}" if d else "n/a"


def money(v) -> str:
    return fe._money(v)


def name_of(p) -> str:
    """The product's name, HTML-escaped."""
    return escape(str(p["display_name"]))


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def product_colors(P: pd.DataFrame) -> dict[str, str]:
    """Line color per product: status color, with healthy products in shades of green (order is stable)."""
    out, h = {}, 0
    for _, p in P.iterrows():
        tier = p["risk_tier"]
        if tier == "Healthy":
            out[p["product_id"]] = HEALTHY_LINES[h % len(HEALTHY_LINES)]
            h += 1
        else:
            out[p["product_id"]] = {"Critical": CRIT, "Warning": WARN_LINE}.get(tier, NODATA)
    return out


def tag(label: str, tier: str) -> str:
    """Rounded status chip: always a sign and a word, never color alone."""
    sign = {"Healthy": "✓", "Insufficient Data": "?"}.get(tier, "⚠")
    _, _, bg, fg = TONE[tier]
    return f'<span class="sr-tag" style="background: {bg}; color: {fg}"><span aria-hidden="true">{sign}</span>{label}</span>'


def panel_head(title: str, right: str = "") -> str:
    return f'<div class="sr-head"><h2 class="sr-h2">{title}</h2>{right}</div>'


# --------------------------------------------------------------------------------------
# Chrome
# --------------------------------------------------------------------------------------
ASSETS = fe.PROJECT_ROOT / "assets"
_MARKS: dict[str, str] = {}


def logo_mark() -> str:
    """The Meskhenet mark for the current theme, as an inline image (its background matches the page)."""
    if MODE not in _MARKS:
        path = ASSETS / f"meskhenet-mark-{MODE}.png"
        _MARKS[MODE] = base64.b64encode(path.read_bytes()).decode() if path.exists() else ""
    data = _MARKS[MODE]
    return f'<img class="sr-logo" src="data:image/png;base64,{data}" alt="" aria-hidden="true">' if data else ""


def brand() -> str:
    return f'<div class="sr-brand">{logo_mark()}<span class="sr-wordmark">Meskhenet <b>AI</b></span></div>'


def footer() -> str:
    """Bottom line on every page: the website, the contact email and the privacy policy."""
    return (f'<div class="sr-footer"><span>© 2026 Meskhenet AI</span>'
            f'<a href="{SITE_URL}" target="_blank" rel="noopener">meskhenetai.com</a>'
            f'<a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>'
            f'<a href="?page=privacy" target="_self">Privacy policy</a></div>')


def period_ends(P: pd.DataFrame) -> list[date]:
    return sorted({d for d in (as_date(x) for x in P["period_end"]) if d})


def _quarter(start: date | None, end: date) -> str:
    """'Q1 2027' when the period is exactly one calendar quarter, else ''."""
    if start and start.day == 1 and start.month % 3 == 1 and (end + timedelta(days=1)).day == 1 \
            and end.year == start.year and end.month == start.month + 2:
        return f"Q{(start.month + 2) // 3} {end.year}"
    return ""


def status_line(who: str, as_of: date, P: pd.DataFrame | None) -> str:
    items = [f'<span class="sr-pill">{escape(who)}</span>', f"<span>As of {mdy(as_of)}</span>"]
    if P is not None:
        pes = period_ends(P)
        if len(pes) == 1:
            starts = {as_date(x) for x in P["period_start"]}
            q = _quarter(starts.pop(), pes[0]) if len(starts) == 1 else ""
            items.append(f"<span>Budget period: {q}, ends {md(pes[0])}</span>" if q else
                         f"<span>Budget period ends {mdy(pes[0])}</span>")
        elif pes:
            items.append(f"<span>Budget periods end {md(pes[0])} to {mdy(pes[-1])}</span>")
        items.append(f'<span>{plural(len(P), "product")}</span>')
    return f'<div class="sr-status">{"".join(items)}</div>'


# --------------------------------------------------------------------------------------
# Derived facts shared by several panels (all read straight from the forecast)
# --------------------------------------------------------------------------------------
def at_risk(P: pd.DataFrame) -> pd.DataFrame:
    return P[P["risk_tier"].isin(["Critical", "Warning"])]


# --------------------------------------------------------------------------------------
# Runway chart (Plotly: hover crosshair and tooltip, like the mockup's pinned tooltip)
# --------------------------------------------------------------------------------------
def _nice_step(span: float) -> float:
    if span <= 0:
        return 1.0
    raw = span / 5
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _money_tick(v: float) -> str:
    if v == 0:
        return "$0"
    if v >= 1e6:
        return f"${v / 1e6:g}M"
    return f"${v / 1e3:g}K"


def runway_figure(traj: pd.DataFrame, P: pd.DataFrame, colors: dict[str, str], as_of: date, chart_end: date,
                  buffer_weeks: float, height: int = 390) -> go.Figure:
    """Money left per product at today's pace. A line at $0 means the money is spent, not that work is done."""
    fig = go.Figure()
    pes = period_ends(P)
    for pe in pes:
        fig.add_annotation(x=pe, y=1, yref="paper", text=f"<b>{md(pe)} budget ends</b>", showarrow=False, yanchor="bottom",
                           xanchor="right", xshift=4, font=dict(size=12, color=PERIOD_LINE))
    if len(pes) == 1 and buffer_weeks:
        fig.add_annotation(x=pes[0], y=1, yref="paper", text=f"{buffer_weeks:g}-week<br>grace", showarrow=False,
                           align="left", xanchor="left", yanchor="top", xshift=4, yshift=-4, font=dict(size=11, color=GOLD_TEXT))

    ymax, ends, starts = 0.0, [], []
    for p in list(P.itertuples(index=False))[::-1]:          # healthy first, so at-risk lines draw on top
        d = traj[(traj["product_id"] == p.product_id) & (traj["scenario"] == "Base")] if not traj.empty else traj
        if d.empty:
            continue
        d = d.sort_values("date")
        dep = as_date(p.base_depletion_date)
        if dep is not None:
            d = d[d["date"] < dep]
        xs, ys = list(d["date"]), list(d["remaining_budget"])
        if dep is not None and dep <= chart_end:
            xs.append(dep)
            ys.append(0.0)
        if not xs:
            continue
        ymax = max(ymax, max(ys))
        name, color, tone = escape(str(p.display_name)), colors[p.product_id], TONE[p.risk_tier][1]
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", name=name, line=dict(color=color, width=3),
                                 hovertemplate=f"<b>{name}</b>  %{{y:$,.0f}}<extra></extra>"))
        starts.append((ys[0], name, tone))
        if dep is not None and dep <= chart_end:
            ends.append((dep, color, tone))
            fig.add_trace(go.Scatter(x=[dep], y=[0], mode="markers", showlegend=False, hoverinfo="skip", cliponaxis=False,
                                     marker=dict(size=12, color=color)))
    # Run-out labels sit under the $0 line, on two alternating rows so close dates don't collide.
    for i, (dep, _, tone) in enumerate(sorted(ends)):
        first = i == 0
        late = (dep - as_of).days / max((chart_end - as_of).days, 1) > 0.8
        fig.add_annotation(x=dep, y=0, text=f"<b>{'Money runs out' if first else 'Runs out'} {md(dep)}</b>", showarrow=False,
                           yanchor="top", yshift=-8 - 15 * (i % 2), xanchor="center" if not late else "right",
                           xshift=0 if not late else 30, font=dict(size=12, color=tone))
    step = _nice_step(ymax)
    top = max(ymax * 1.1, step)
    # Names sit above the start of each line; one that would touch the name above it goes under its line instead.
    above = None
    for y, name, tone in sorted(starts, reverse=True):
        under = above is not None and above - y < top * 0.09
        fig.add_annotation(x=as_of, y=y, text=f"<b>{name}</b>", showarrow=False, xanchor="left", xshift=8,
                           yanchor="top" if under else "bottom", yshift=-13 if under else 1, font=dict(size=13, color=tone), bgcolor=NAME_BG, borderpad=0)
        above = y - (top * 0.09 if under else 0)
    gap = (chart_end - as_of) * 0.09                          # labels closer than this would collide on a phone
    months = [d for i in range(37) if as_of + gap < (
        d := date(as_of.year + (as_of.month + i) // 12, (as_of.month + i) % 12 + 1, 1)) < chart_end - gap]
    days = [as_of, *months[::max(1, math.ceil(len(months) / 6))], chart_end]
    ticks = [i * step for i in range(int(top // step) + 1)]
    room = top * (0.14 if len(ends) > 1 else 0.09 if ends else 0)
    for pe in pes:                                           # from the $0 line up, clear of the labels below it
        if buffer_weeks:
            fig.add_shape(type="rect", x0=pe, x1=min(pe + timedelta(weeks=buffer_weeks), chart_end), y0=0, y1=top,
                          fillcolor=BAND, line_width=0, layer="below")
        fig.add_shape(type="line", x0=pe, x1=pe, y0=0, y1=top, line=dict(width=2, dash="dash", color=PERIOD_LINE))
    fig.add_hline(y=0, line_width=1, line_color=AXIS, layer="below")
    fig.update_layout(
        height=height, margin=dict(l=8, r=26, t=24, b=8), showlegend=False, hovermode="x unified",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, size=12, color=INK2),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=LINE, font=dict(family=FONT, size=13, color=INK)),
        xaxis=dict(range=[as_of, chart_end], hoverformat="%b %-d, %Y", tickangle=0, tickvals=days, ticktext=[md(d) for d in days], showgrid=False, automargin=True,
                   showline=False, ticks="", showspikes=True, spikemode="across", spikecolor=INK2,
                   spikethickness=1, spikedash="dot", fixedrange=True),
        yaxis=dict(range=[-room, top], tickvals=ticks, ticktext=[_money_tick(t) for t in ticks], automargin=True,
                   gridcolor=GRID, zeroline=False, showline=False, fixedrange=True),
    )
    return fig


def chart_head() -> str:
    return (panel_head("Money left, by product", '<span class="sr-muted">At today’s spending pace</span>')
            + '<p class="sr-chartnote">This chart tracks <strong>budget, not work</strong>. A line reaching $0 means the money '
              'is spent, not that the product is finished. For finish dates, see “When will the work be done?” below.</p>')


# --------------------------------------------------------------------------------------
# Dashboard: headline, key numbers, decisions
# --------------------------------------------------------------------------------------
def headline(P: pd.DataFrame, K: dict) -> str:
    n, n_risk = int(K["product_count"]), int(K["products_at_cliff_risk"])
    pes = period_ends(P)
    when = md(pes[0]) if len(pes) == 1 else "their budget period ends"
    if n_risk == 0:
        nodata = int((P["risk_tier"] == "Insufficient Data").sum())
        if nodata:
            return f"{nodata} of {n} products can’t be checked until missing numbers are filled in."
        return f"{'All ' + str(n) + ' products have' if n > 1 else 'Your product has'} enough money to reach {when}."

    def early(p) -> bool:
        pe = as_date(p["period_end"])
        return pe is not None and any(d is not None and d < pe for d in
                                      (as_date(p["base_depletion_date"]), as_date(p["slip_depletion_date"])))
    near = "before" if all(early(p) for _, p in at_risk(P).iterrows()) else "around"
    return f"{n_risk} of {n} products may run out of money {near} {when}."


def support_line(P: pd.DataFrame, as_of: date) -> str:
    """One or two sentences: who runs out first, its schedule problem, and the first decision."""
    out = []
    first = at_risk(P).dropna(subset=["base_depletion_date"]).sort_values("base_depletion_date").head(1)
    late = P[P["schedule_status"] == "Late"]
    if len(first):
        p = first.iloc[0]
        text = f"{name_of(p)} runs out first, on {md(as_date(p['base_depletion_date']))}"
        if p["schedule_status"] == "Late":
            text += f", and would finish its work after its {md(as_date(p['target_release_date']))} due date"
        elif p["schedule_status"] == "At risk":
            text += f", and would miss its {md(as_date(p['target_release_date']))} due date if work slips"
        out.append(text + ".")
        late = late[late["product_id"] != p["product_id"]]
    if len(late):
        names = [escape(n) for n in late["display_name"]]
        out.append(f"{fe.join_names(names)} {'is' if len(late) == 1 else 'are'} "
                   f"{'also ' if out and 'after its' in out[0] else ''}on pace to miss {'its' if len(late) == 1 else 'their'} due "
                   f"date{'' if len(late) == 1 else 's'}.")
    nodata = [escape(n) for n in P.loc[P["risk_tier"] == "Insufficient Data", "display_name"]]
    if nodata and len(at_risk(P)):                       # with nothing at risk, the headline already says it
        out.append(f"{fe.join_names(nodata)} can’t be checked until missing numbers are filled in.")
    decs = fe.leadership_decisions(P, as_of)
    if decs:
        d = decs[0].due
        out.append(f"The first decision was due {md(d)}." if d < as_of else
                   f"The first decision is due {'today' if d == as_of else md(d)}.")
    return " ".join(out)


def hero(P: pd.DataFrame, K: dict, as_of: date) -> str:
    support = support_line(P, as_of)
    return f'<h1 class="sr-h1">{headline(P, K)}</h1>' + (f'<p class="sr-support">{support}</p>' if support else "")


def kpi_cards(P: pd.DataFrame, K: dict) -> str:
    n, n_risk = int(K["product_count"]), int(K["products_at_cliff_risk"])
    burn, contr = K["portfolio_weekly_burn"], K["portfolio_contractor_weekly_burn"]
    counted = P[P["base_unfunded_points"].notna()]           # "of 530 left" covers the same products as the points
    backlog = float(counted["remaining_backlog_points"].sum())
    counts = P["risk_tier"].value_counts()
    mix = [f"{int(counts[t])} {w}" for t, w in (("Critical", "critical"), ("Warning", "warning"),
                                                ("Insufficient Data", "missing data")) if counts.get(t, 0)]
    dated, late, risk = (int(K[k]) for k in ("products_with_due_date", "products_late", "products_schedule_at_risk"))
    due_mix = [f"{v} {w}" for v, w in ((late, "late"), (risk, "at risk")) if v]
    left_out = len(fe.uncounted_products(P))
    cards = [
        ("Money left", money(K["total_remaining_budget"]), f"across {plural(n, 'product')}", False),
        ("Spending per week", money(burn) if burn or not left_out else "Not known",
         (f"{contr / burn * 100:.0f}% on contractors" if burn else "" if left_out else "No spending found")
         + (("; " if burn else "") + f"{plural(left_out, 'product')} not counted" if left_out else ""), False),
        ("Products at risk", f"{n_risk} of {n}", ", ".join(mix) or "None", n_risk > 0),
        ("Work the money won’t cover", f"{K['unfunded_backlog_points']:,.0f} pts" if len(counted) else "Not known",
         f"of {backlog:,.0f} left; {K['slip_unfunded_backlog_points']:,.0f} if work slips" if len(counted) else
         "Numbers are missing", False),
        ("Due dates at risk", f"{late + risk} of {dated}" if dated else "Not set",
         (", ".join(due_mix) or "All on track") if dated else "Add due dates to see finish risk", late + risk > 0),
    ]
    return '<div class="sr-kpis">' + "".join(
        f'<div class="sr-kpi"><span>{lab}</span><b{" class=" + chr(34) + "sr-bad" + chr(34) if bad else ""}>{val}</b>'
        f'<span>{cap}</span></div>' for lab, val, cap, bad in cards) + "</div>"


def decisions_card(P: pd.DataFrame, as_of: date) -> str:
    decs = fe.leadership_decisions(P, as_of)
    if not decs:
        return f'{panel_head("Decisions needed")}<p class="sr-explain">No decisions are needed right now.</p>'
    items = []
    for d in decs:
        tint, fg, _, _ = TONE[d.tier]
        when = "Overdue" if d.due < as_of else "Today" if d.due == as_of else md(d.due)
        note = f" (was due {md(d.due)})" if d.due < as_of else ""
        items.append(f'<li style="background: {tint}"><b style="color: {fg}">{when}</b>'
                     f'<span>{escape(fe.decision_text(d, P))}{note}</span></li>')
    return (f'{panel_head("Decisions needed")}<p class="sr-explain" style="margin-top: 4px">Soonest first</p>'
            f'<ol class="sr-decisions">{"".join(items)}</ol>')


# --------------------------------------------------------------------------------------
# When will the work be done? One lane per product (finish dates, not a burndown)
# --------------------------------------------------------------------------------------
SCHEDULE_TIER = {"Late": "Critical", "At risk": "Warning", "On track": "Healthy"}


def _days(p, d: date, due: date) -> str:
    n = (d - due).days
    if n == 0:
        return f"on its {md(due)} due date"
    return f"{plural(abs(n), 'day')} {'after' if n > 0 else 'before'} its {md(due)} due date"


def finish_sentence(p) -> str:
    """The plain sentence above each lane."""
    base, slip, due = (as_date(p[k]) for k in ("base_completion_date", "slip_completion_date", "target_release_date"))
    if base is None:
        return "Can’t estimate a finish date: points left or sprint numbers are missing."
    if due is None:
        return f"No due date: done {md(base)} at today’s pace" + (f", {md(slip)} if work slips." if slip else ".")
    status = p["schedule_status"]
    if status == "Late":
        return f"Late: done {md(base)}, {_days(p, base, due)}." + (f" {md(slip)} if work slips." if slip else "")
    if status == "At risk":
        return f"At risk: done {md(base)}, on time. {md(slip)} (late) if work slips."
    return f"On track: done {md(base)}, {_days(p, base, due)}."


def _dot(color: str, hollow: bool = False) -> str:
    return (f'<circle cx="8" cy="8" r="6" fill="{SURFACE}" stroke="{color}" stroke-width="2"/>' if hollow else
            f'<circle cx="8" cy="8" r="7" fill="{color}"/>')


def finish_timeline(P: pd.DataFrame, as_of: date, colors: dict[str, str]) -> str:
    tick_red = TONE["Critical"][1]
    diamond = f'<path d="M8 0 L16 8 L8 16 L0 8 Z" fill="{INK}"/>'
    img = lambda body: svg_img(body, 16, 16, "0 0 16 16")                    # noqa: E731
    pes = period_ends(P)
    dates = [d for _, p in P.iterrows() for d in (as_date(p["base_completion_date"]), as_date(p["slip_completion_date"]),
                                                  as_date(p["target_release_date"])) if d]
    dates += [d for _, p in at_risk(P).iterrows() if (d := as_date(p["base_depletion_date"]))] + pes
    latest = max(dates, default=as_of + timedelta(days=60))
    cap = as_of + timedelta(days=max(180, 2 * (max(pes) - as_of).days if pes else 0))      # one far-off finish can't squash the rest
    end = max(min(latest, cap), as_of + timedelta(days=14))
    span = (end - as_of).days
    pct = lambda d: (d - as_of).days / span * 97                               # noqa: E731  (room for the last marker)

    months, d = [], date(as_of.year + as_of.month // 12, as_of.month % 12 + 1, 1)
    while d <= end:
        months.append(d)
        d = date(d.year + d.month // 12, d.month % 12 + 1, 1)
    months = months[::max(1, math.ceil(len(months) / 7))]
    grid = "".join(f'<span style="left: {pct(m):.2f}%; top: 0; bottom: 0; width: 1px; background: {GRID}; opacity: 0.6"></span>' for m in months)

    rows = []
    for _, p in P.iterrows():
        color, tier = colors[p["product_id"]], SCHEDULE_TIER.get(p["schedule_status"])
        base, slip, due, out, pe = (as_date(p[k]) for k in ("base_completion_date", "slip_completion_date",
                                                            "target_release_date", "base_depletion_date", "period_end"))
        marks = [grid]
        at = lambda d, body, title: (f'<span title="{escape(title)}" style="left: calc({pct(d):.2f}% - 8px); bottom: 24px">'  # noqa: E731,B023
                                     f'{img(body)}</span>') if as_of <= d <= end else ""
        if pe and as_of <= pe <= end:
            marks.append(f'<span style="left: {pct(pe):.2f}%; top: 0; bottom: 0; border-left: 2px dashed {PERIOD_LINE}"></span>')
        if base:
            b = max(min(base, end), as_of)
            marks.append(f'<span style="left: 0; width: {pct(b):.2f}%; bottom: 29px; height: 6px; border-radius: 3px; '
                         f'background: {color}; opacity: 0.35"></span>')
            if slip and slip > base and base < end:
                marks.append(f'<span style="left: {pct(b):.2f}%; width: {pct(min(slip, end)) - pct(b):.2f}%; bottom: 31px; '
                             f'border-top: 2px dashed {color}"></span>')
        if due:
            marks.append(at(due, diamond, f"Due {md(due)}"))
        if slip:
            marks.append(at(slip, _dot(color, True), f"Done {md(slip)} if work slips"))
        if base:
            marks.append(at(base, _dot(color), f"Done {md(base)} at today’s pace"))
        if out and p["risk_tier"] in ("Critical", "Warning") and as_of <= out <= end:
            x = pct(out)
            shift = "0" if x < 12 else "-100%" if x > 88 else "-50%"
            marks.append(f'<span style="left: calc({x:.2f}% - 1.5px); bottom: 22px; width: 3px; height: 20px; background: {tick_red}"></span>'
                         f'<span style="left: {x:.2f}%; bottom: 3px; transform: translateX({shift}); font-size: 11px; '
                         f'padding: 0 3px; background: {SURFACE}; z-index: 1; '
                         f'color: {tick_red}">money runs out {md(out)}</span>')
        say = f'<div class="sr-fin-say" style="color: {TONE[tier][1] if tier else INK2}"><span>{finish_sentence(p)}</span></div>'
        rows.append(f'<div class="sr-fin-row"><div class="sr-fin-name">{name_of(p)}</div>'
                    f'<div class="sr-fin-lane">{"".join(marks)}{say}</div></div>')
    axis = f'<span class="sr-hide-sm" style="left: 0">{md(as_of)}</span>' + "".join(
        f'<span{" class=" + chr(34) + "sr-hide-sm" + chr(34) if pct(m) < 5 else ""} style="left: {pct(m):.2f}%">{md(m)}</span>'
        for m in months if pct(m) > 4)
    top = (f'<div class="sr-fin-row"><div class="sr-hide-sm"></div><div class="sr-fin-top"><span style="left: {pct(pes[0]):.2f}%">'
           f'{md(pes[0])} budget ends</span></div></div>') if len(pes) == 1 and as_of <= pes[0] <= end else ""
    legend = "".join(f"<span>{img(b)}{t}</span>" for b, t in (
        (_dot(INK2), "Done at today’s pace"), (_dot(INK2, True), "Done if work slips"), (diamond, "Due date"),
        (f'<rect x="6.5" y="0" width="3" height="16" fill="{tick_red}"/>', "Money runs out")))
    return (panel_head("When will the work be done?", '<span class="sr-muted">Forecast from each team’s sprint numbers</span>')
            + '<p class="sr-explain">Finish date = points left divided by the points each team really finishes per sprint, after '
              '<abbr title="Planned work that isn’t finished by the end of the sprint and moves to the next one">carryover</abbr> and '
              '<abbr title="Time spent fixing or redoing work already marked done">rework</abbr>.</p>'
            + f'<div class="sr-legend">{legend}</div><div class="sr-fin">{top}{"".join(rows)}'
              f'<div class="sr-fin-row"><div class="sr-hide-sm"></div><div class="sr-fin-axis">{axis}</div></div></div>')


# --------------------------------------------------------------------------------------
# All products
# --------------------------------------------------------------------------------------
def contractors_leaving(p) -> str:
    if p["rolloff"]:
        return f"{len(p['rolloff'])} by {md(max(r['contract_end_date'] for r in p['rolloff']))}"
    pe = as_date(p["period_end"])
    burn = num(p["contractor_weekly_burn"])                  # None: spending isn't known, so there may be contractors
    return f"None before {md(pe)}" if (burn is None or burn > 0) and pe else "None"


def products_table(P: pd.DataFrame, K: dict) -> str:
    heads = [("Product", "", ""), ("Money status", "", "Critical: runs out before the budget period ends. Warning: runs out early only if "
                               "work slips, or in the grace period. Healthy: lasts past both."),
             ("Money left", "sr-num", ""), ("Per week", "sr-num", "Spending per week at today’s pace"),
             ("Runs out", "", "When the money is spent at today’s pace"),
             ("If work slips", "", "When the money is spent if spending rises and more work is carried over or redone"),
             ("Due date", "", ""), ("Work done by", "", "Points left divided by the points the team really finishes per sprint"),
             ("Contractors leaving", "", "Contracts ending before the budget period ends or in the grace period")]
    widths = (11, 11, 10, 9, 9, 9, 15, 12, 14)
    thead = "".join(f'<th scope="col" class="{c}" style="width: {w}%"{f" title={chr(34)}{escape(t)}{chr(34)}" if t else ""}>{h}</th>'
                    for (h, c, t), w in zip(heads, widths))
    rows = []
    for i, (_, p) in enumerate(P.iterrows()):
        tier, pe = p["risk_tier"], as_date(p["period_end"])
        dep, slip, due = (as_date(p[k]) for k in ("base_depletion_date", "slip_depletion_date", "target_release_date"))
        base_done, slip_done = as_date(p["base_completion_date"]), as_date(p["slip_completion_date"])

        def when(d):
            if d is None:
                return "Not known" if tier == "Insufficient Data" else "Not in sight"
            if pe and d < pe:
                return f'<strong style="color: {TONE["Critical" if d == dep else "Warning"][1]}">{md(d)}</strong>'
            return md(d)
        slip_txt = when(slip) if tier != "Critical" else (md(slip) if slip else "Not known")
        st = p["schedule_status"]
        due_txt = "None set" if due is None else (f'<div class="sr-due"><strong>{md(due)}</strong>'
                                                 + tag(st if st in SCHEDULE_TIER else "Can’t estimate",
                                                       SCHEDULE_TIER.get(st, "Insufficient Data")) + "</div>")
        done_txt = md(base_done) if base_done else "Not known"
        if base_done and slip_done and st in ("Late", "At risk"):
            done_txt += f' <span class="sr-muted">({md(slip_done)} if slips)</span>'
        cells = [(tag(TIER_LABEL[tier], tier), ""), (money(p["remaining_budget"]), "sr-num"), (money(p["base_weekly_burn"]), "sr-num"),
                 (when(dep), ""), (slip_txt, ""), (due_txt, ""), (done_txt, ""), (contractors_leaving(p), "")]
        rows.append(f'<tr><th scope="row"><a href="#product-{i}">{name_of(p)}</a></th>'
                    + "".join(f'<td class="{c}">{v}</td>' for v, c in cells) + "</tr>")
    people = {r["member_id"] for ro in P["rolloff"] for r in ro}
    due_risk = int(K["products_late"]) + int(K["products_schedule_at_risk"])
    foot = (f'<tr><th scope="row">Total</th><td>{int(K["products_at_cliff_risk"])} at risk</td>'
            f'<td class="sr-num">{money(K["total_remaining_budget"])}</td><td class="sr-num">{money(K["portfolio_weekly_burn"])}</td>'
            f'<td></td><td></td><td>{plural(due_risk, "due date") + " at risk" if K["products_with_due_date"] else ""}</td><td></td>'
            f'<td>{"1 person" if len(people) == 1 else f"{len(people)} people" if people else "None"}</td></tr>')
    return (panel_head("All products", '<span class="sr-muted">Riskiest first. Click a product for details.</span>')
            + f'<div class="sr-tablewrap" style="margin-top: 12px"><table class="sr-table"><thead><tr>{thead}</tr></thead>'
              f'<tbody>{"".join(rows)}</tbody><tfoot>{foot}</tfoot></table></div>')


def cta() -> str:
    return ('<div class="sr-cta"><h2>See this for your own teams</h2><p>Fill in one short spreadsheet: your products, your team and '
            'three sprint numbers. Upload it and your dashboard is ready in minutes. No Jira, no timesheets, no names.</p></div>')


# --------------------------------------------------------------------------------------
# Products: the numbers inside each product's section
# --------------------------------------------------------------------------------------
def product_facts(p) -> str:
    pe, dep, slip = (as_date(p[k]) for k in ("period_end", "base_depletion_date", "slip_depletion_date"))
    due, base_done, slip_done = (as_date(p[k]) for k in ("target_release_date", "base_completion_date", "slip_completion_date"))
    gap, slip_gap, share = (num(p[k]) for k in ("base_gap_at_period_end", "slip_gap_at_period_end", "contractor_share_pct"))
    deliver, backlog = num(p["base_deliverable_points"]), num(p["remaining_backlog_points"])
    n = lambda k, nd=0: fe._fmt_num(p[k], nd)                                  # noqa: E731

    def over(v):
        return "n/a" if v is None else f"{money(v)} left over" if v >= 0 else f"{money(-v)} short"

    def rel(d):
        if d is None or pe is None:
            return ""
        k = (d - pe).days
        return "on the day the period ends" if k == 0 else f"{plural(abs(k), 'day')} {'after' if k > 0 else 'before'} {md(pe)}"
    covered = "n/a" if deliver is None or backlog is None else (f"All {backlog:.0f} points" if deliver >= backlog
                                                                else f"{deliver:.0f} of {backlog:.0f} points")
    facts = [
        ("Money left", money(p["remaining_budget"]), ""),
        ("Spending per week", money(p["base_weekly_burn"]),
         f"employees {money(p['fte_weekly_burn'])}, contractors {money(p['contractor_weekly_burn'])}"
         + (f" ({share:.0f}%)" if share is not None else "")),
        ("Runs out at today’s pace", md(dep) if dep else "n/a", rel(dep)),
        ("Runs out if work slips", md(slip) if slip else "n/a", rel(slip)),
        (f"At period end ({md(pe)})", over(gap), f"if work slips: {over(slip_gap)}"),
        ("Work the money covers", covered, f"not covered if work slips: {n('slip_unfunded_points')} points"),
        ("Points finished per sprint", n("base_net_velocity", 1),
         f"{n('avg_velocity_points')} planned, {n('carryover_pct')}% not finished, {n('rework_pct')}% redone"),
        ("Due date", (md(due) + (f" ({p['deadline_type'].lower()} deadline)" if p["deadline_type"] else "")) if due else "None set",
         p["schedule_status"] if due else ""),
        ("Work done at today’s pace", md(base_done) if base_done else "n/a", f"if work slips: {md(slip_done)}" if slip_done else ""),
    ]
    return '<dl class="sr-facts">' + "".join(
        f"<div><dt>{k}</dt><dd>{v}{f'<small>{s}</small>' if s else ''}</dd></div>" for k, v, s in facts) + "</dl>"


# --------------------------------------------------------------------------------------
# Privacy policy (public page at ?page=privacy; Google requires a link before publishing sign-in)
# --------------------------------------------------------------------------------------
PRIVACY_EFFECTIVE = "December 3, 2026"


def privacy_policy(contact: str) -> str:
    """Plain-language policy that describes what the app actually does. `contact` is Markdown."""
    return f"""# Meskhenet AI privacy policy

*Effective {PRIVACY_EFFECTIVE}*

Meskhenet AI turns a team's budget, staffing and sprint numbers into a runway forecast and a short brief
for leadership. This page explains what we collect, why, and how to have it deleted.

### What we collect

- **Your sign-in details.** When you sign in with Google, we receive your **email address and name**.
  We use your email only to decide which private page you can see. We don't receive your Google password,
  contacts, files or anything else from your Google account.
- **The spreadsheet you upload.** The template asks for product budgets, allocation percentages,
  hourly rates (role averages are fine), contract end dates, optional due dates and sprint metrics. It does not need real
  names: the name column accepts any label, such as "Contractor Dev 1".
- **What we compute from it.** Your forecast, brief and summary, plus a record of each upload
  (file name, who uploaded it and when) so we can show what changed since last time.

The public demo uses a fictional company and doesn't ask you to sign in or upload anything.

### How we use it

Only to produce and show your forecast, brief and history, to follow up with you, and to reply when you
contact us.

**Email alerts to us.** When someone starts a free trial or uploads a spreadsheet, we email ourselves a short
alert so we can follow up. It contains your email address, your company name (if set up), the file name,
how many products the file has and how many are at risk, whether the summary was written, and, if an upload
fails, the reason. It never contains your spreadsheet's contents or the names in it. These alerts are sent
through our Gmail account (Google).
We don't sell your data, use it for advertising, or share it with other clients. Each email address
sees only its own company's page.

### Who processes it for us

- **Streamlit Community Cloud** (Snowflake) hosts the website.
- **Supabase** stores uploaded spreadsheets and results in a private storage bucket that isn't
  reachable from the public internet without our secret key.
- **Anthropic (Claude)** writes the plain-English summary. It receives your *computed results*
  (product names, dollar amounts, dates and member IDs), not the names in your spreadsheet.
  Anthropic's commercial terms say API inputs aren't used to train its models.
- **Google** handles sign-in, and Gmail carries the email alerts described above.

Each of these providers has its own privacy policy and security practices.

### How long we keep it, and how to delete it

We keep your uploads so we can show what changed between uploads. You can delete every uploaded
spreadsheet, brief and summary for your company at any time: **How it works → Delete my company's data**.
To have your sign-in removed as well, contact us and we'll do it.

### Cookies

We use cookies only to keep you signed in and to protect the site against forged requests.
We don't use advertising or tracking cookies. The hosting provider may keep standard technical logs
and usage statistics under its own policy.

### Changes and contact

If this policy changes, we'll update the date at the top. Questions or deletion requests: {contact}.
"""
