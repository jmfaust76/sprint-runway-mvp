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
        GRID="#ECE9E1", AXIS="#CFCABD", BAND="#FBF3E0", PERIOD_LINE=SAPPHIRE,
        WARN_LINE="#C27C04", NODATA="#7C6FE0", CRIT_TEXT="#DC2626",
        HEALTHY_LINES=["#059669", "#065F46", "#3F9E2E", "#0B7A55"],   # deeper greens: 3:1 or better on white
        SOFT={"Critical": "#FDECEC", "Warning": "#FEF3DC", "Healthy": "#E3F6EF", "Insufficient Data": "#EFEDFB"},
        SHADOW="0 1px 2px rgba(18, 21, 28, 0.04), 0 8px 24px rgba(18, 21, 28, 0.05)",
        GLASS="none", LABEL_BG="rgba(255, 255, 255, 0.85)",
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
        LABEL_BG="rgba(22, 25, 32, 0.85)",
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
[data-testid="stMainBlockContainer"] {{ max-width: 1440px; padding: 0 28px 48px; }}
.stApp {{ -webkit-font-smoothing: antialiased; font-variant-numeric: tabular-nums; }}
.st-key-sr-theme-js {{ display: none; }}

.st-key-sr-topbar {{
  padding: 10px 0; margin-bottom: 4px;
  background: {PAGE}; box-shadow: 0 0 0 100vmax {PAGE}, 0 1px 0 100vmax {GOLD_LINE}; clip-path: inset(0 -100vmax -1px);
}}
.st-key-sr-topbar .st-key-scenario {{ margin-left: auto; }}
.sr-brand {{ display: flex; align-items: center; gap: 10px; white-space: nowrap; }}
.sr-logo {{ display: block; height: 34px; width: auto; }}
.sr-wordmark {{ font-family: {MARK_FONT}; font-size: 19px; font-weight: 600; letter-spacing: 0.04em; color: {INK}; }}
.sr-wordmark b {{ font-weight: 600; color: {GOLD_TEXT}; }}
.sr-strip {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px 18px; font-size: 13px; color: {INK2}; }}
.sr-strip span {{ display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }}
.sr-strip .sr-pill {{ padding: 5px 10px; border-radius: 6px; background: {SURFACE}; border: 1px solid {LINE}; color: {INK}; font-weight: 500; }}

.st-key-sr-strip {{ padding: 10px 0 2px; }}
[data-testid="stExpander"] details {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; }}
div[class*="st-key-sr-panel"] [data-testid="stMarkdownContainer"] li {{ margin-bottom: 2px; }}

/* tabs: gold underline */
[data-testid="stTab"] p {{ font-size: 15px; font-weight: 500; color: {INK2}; }}
[data-testid="stTab"][aria-selected="true"] p {{ color: {INK}; font-weight: 600; }}
[role="tablist"] .react-aria-SelectionIndicator {{ background-color: {GOLD_TEXT} !important; }}

/* ---------- panels ---------- */
div[class*="st-key-sr-panel"] {{
  background: {GLASS}, {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 24px; box-sizing: border-box;
}}
.st-key-sr-panel-summary [data-testid="stMarkdownContainer"] p,
.st-key-sr-panel-summary [data-testid="stMarkdownContainer"] li {{ font-size: 16px; line-height: 1.5; max-width: 80ch; }}
.sr-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px 12px; flex-wrap: wrap; }}
.sr-h2 {{ margin: 0; font-family: {HEAD_FONT}; font-size: 20px; line-height: 1.2; font-weight: 600; letter-spacing: -0.01em; color: {INK}; }}
.sr-muted {{ font-size: 13px; color: {INK2}; }}
.sr-cap {{ font-size: 12px; line-height: 1.35; color: {INK2}; }}

/* verdict + headline numbers */
.sr-verdict {{ margin: 14px 0 0; font-family: {HEAD_FONT}; font-size: 30px; line-height: 1.15; font-weight: 600; letter-spacing: -0.02em; max-width: 22em; text-wrap: balance; color: {INK}; }}
.sr-support {{ margin: 8px 0 0; font-size: 16px; line-height: 1.45; color: {INK2}; max-width: 62ch; }}
.sr-kpis {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); margin-top: 20px; border-top: 1px solid {GOLD_LINE}; }}
.sr-kpi {{ min-width: 0; padding: 18px 22px 18px 0; display: flex; flex-direction: column; gap: 8px; }}
.sr-kpi:nth-child(2n) {{ padding-left: 22px; border-left: 1px solid {LINE}; }}
.sr-kpi:nth-child(n+3) {{ border-top: 1px solid {LINE}; }}
.sr-kpi-value {{ font-size: 30px; line-height: 1.05; font-weight: 600; letter-spacing: -0.025em; color: {INK}; }}
.sr-bar {{ display: flex; gap: 2px; height: 6px; }}
.sr-bar > span {{ min-width: 4px; height: 100%; border-radius: 3px; }}

/* timeline */
.sr-tl {{ margin: 16px 0 0; padding: 0 !important; list-style: none; }}
.sr-tl li {{ margin: 0 !important; padding: 0 !important; }}
.sr-tl li {{ display: grid; grid-template-columns: 56px 14px minmax(0, 1fr); column-gap: 12px; }}
.sr-tl-date {{ font-size: 14px; font-weight: 600; color: {INK}; }}
.sr-tl-rail {{ display: flex; flex-direction: column; align-items: center; }}
.sr-tl-rail i {{ flex: 1 1 auto; width: 1.5px; margin-top: 4px; background: {LINE}; }}
.sr-tl-body {{ display: flex; flex-direction: column; min-width: 0; padding-bottom: 14px; font-size: 14px; line-height: 1.4; color: {INK}; }}
.sr-tl li:last-child .sr-tl-body {{ padding-bottom: 0; }}
.sr-tl-tag {{ font-size: 13px; font-weight: 600; color: {ACCENT_TEXT}; }}
.sr-tl-tag.sr-overdue {{ color: {CRIT_TEXT}; }}

/* products */
.sr-status {{ display: grid; grid-template-columns: repeat(var(--n, 3), minmax(0, 1fr)); min-width: 0; }}
.sr-status > div {{ min-width: 0; padding-right: 16px; display: flex; flex-direction: column; gap: 6px; }}
.sr-status > div + div {{ padding-left: 18px; border-left: 1px solid {LINE}; }}
.sr-status-count {{ font-size: 24px; line-height: 1.1; font-weight: 600; letter-spacing: -0.02em; color: {INK}; }}
.sr-track {{ height: 6px; border-radius: 3px; }}
.sr-track > div {{ height: 100%; border-radius: 3px; }}
.sr-legend {{ display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 12px; color: {INK2}; }}
.sr-legend span {{ display: inline-flex; align-items: center; gap: 6px; }}
.sr-sw {{ width: 14px; height: 6px; border-radius: 3px; }}
.sr-cards {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; }}
.sr-card {{
  background: {GLASS}, {SURFACE}; border: 1px solid {CARD_LINE}; border-radius: 8px; padding: 20px; min-width: 0;
  box-shadow: {SHADOW}; display: flex; flex-direction: column; gap: 16px;
}}
.sr-card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
.sr-card h3 {{ margin: 0; padding: 0; font-family: {HEAD_FONT}; font-size: 17px; font-weight: 600; letter-spacing: -0.01em; color: {INK}; }}
.sr-big {{ margin-top: 2px; font-size: 30px; line-height: 1.1; font-weight: 600; letter-spacing: -0.022em; color: {INK}; }}
.sr-facts {{ margin: 0; padding: 0 !important; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; }}
.sr-facts dt {{ font-size: 12px; color: {INK2}; }}
.sr-facts dd {{ margin: 1px 0 0; font-size: 14px; font-weight: 600; color: {INK}; }}
.sr-chip {{ display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px 3px 7px; border-radius: 6px; font-size: 13px; font-weight: 600; color: {INK}; white-space: nowrap; }}
.sr-meter-bar {{ display: flex; gap: 2px; height: 10px; }}
.sr-meter-bar > span {{ min-width: 6px; height: 100%; border-radius: 5px; }}
.sr-meter-axis {{ position: relative; height: 16px; font-size: 12px; line-height: 16px; color: {INK2}; }}
.sr-meter-axis span {{ position: absolute; white-space: nowrap; }}
.sr-note {{ margin-top: auto; display: flex; gap: 10px; padding: 12px 14px; border-radius: 6px; font-size: 14px; line-height: 1.45; color: {INK}; }}
.sr-note i {{ flex: none; width: 8px; height: 8px; margin-top: 6px; border-radius: 50%; }}
.sr-empty {{ padding: 24px; border-radius: 8px; background: {PAGE}; color: {INK2}; font-size: 14px; }}

/* weekly burn */
.sr-burn {{ display: flex; flex-direction: column; gap: 16px; margin-top: 16px; }}
.sr-burn-row {{ display: grid; grid-template-columns: 64px minmax(0, 1fr) 100px; align-items: center; gap: 12px; }}
.sr-burn-bar {{ display: flex; gap: 2px; height: 14px; }}
.sr-burn-bar > span {{ height: 100%; border-radius: 4px; }}
.sr-burn-val {{ display: flex; flex-direction: column; align-items: flex-end; line-height: 1.25; }}
.sr-takeaway {{ margin: 18px 0 0; padding-top: 14px; border-top: 1px solid {GOLD_LINE}; display: flex; gap: 8px; font-size: 14px; line-height: 1.45; color: {INK}; }}

/* chart legend */
.sr-chart-legend {{ display: flex; flex-wrap: wrap; gap: 8px 16px; font-size: 13px; color: {INK2}; }}
.sr-chart-legend span {{ display: inline-flex; align-items: center; gap: 6px; }}
.sr-box {{ display: inline-flex; align-items: center; justify-content: center; width: 14px; height: 14px; border-radius: 4px; }}

/* leadership view */
.sr-lead-head {{ margin: 6px 0 0; font-family: {HEAD_FONT}; font-size: 34px; line-height: 1.12; font-weight: 600; letter-spacing: -0.022em; color: {INK}; max-width: 24em; text-wrap: balance; }}
.sr-lead-nums {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: 20px; }}
.sr-lead-num {{ padding: 16px 18px; border-radius: 8px; background: {PAGE}; border: 1px solid {LINE}; display: flex; flex-direction: column; gap: 4px; min-width: 0; }}
.sr-lead-num b {{ font-size: 28px; line-height: 1.1; font-weight: 600; letter-spacing: -0.02em; color: {INK}; }}
.sr-decisions {{ margin: 14px 0 0; padding: 0 !important; list-style: none; display: flex; flex-direction: column; gap: 10px; }}
.sr-decisions li {{ margin: 0 !important; display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: 14px; align-items: start; padding: 14px 16px; border-radius: 8px; background: {ACCENT_SOFT}; }}
.sr-decisions .sr-when {{ font-size: 15px; font-weight: 600; color: {ACCENT_TEXT}; }}
.sr-decisions .sr-when.sr-late {{ color: {CRIT_TEXT}; }}
.sr-decisions .sr-what {{ font-size: 16px; line-height: 1.45; color: {INK}; }}
.sr-rows {{ margin-top: 12px; display: flex; flex-direction: column; }}
.sr-row {{ display: grid; grid-template-columns: 130px minmax(0, 1.1fr) minmax(0, 2fr); gap: 16px; align-items: center; padding: 16px 0; border-top: 1px solid {LINE}; }}
.sr-row-name b {{ display: block; font-size: 17px; font-weight: 600; color: {INK}; }}
.sr-row-date {{ font-size: 20px; font-weight: 600; letter-spacing: -0.015em; color: {INK}; }}
.sr-row-say {{ font-size: 16px; line-height: 1.45; color: {INK}; }}

/* footer */
.sr-footer {{ margin-top: 32px; padding-top: 16px; border-top: 1px solid {GOLD_LINE}; display: flex; flex-wrap: wrap; gap: 6px 20px; font-size: 13px; color: {INK2}; }}
.sr-footer a {{ color: {INK2}; }}
.sr-footer a:hover {{ color: {GOLD_TEXT}; }}

/* ---------- phones ---------- */
@media (max-width: 640px) {{
  [data-testid="stMainBlockContainer"] {{ padding: 0 16px 32px; }}
  .st-key-sr-topbar .st-key-client {{ order: 3; flex: 1 0 100%; width: 100% !important; max-width: none !important; }}
  .st-key-sr-topbar .st-key-write_reports {{ display: none; }}
  .st-key-sr-topbar {{ position: relative; padding-right: 40px; }}
  .st-key-sr-topbar .st-key-theme_switch {{ position: absolute; top: 12px; right: 0; width: auto !important; }}
  .sr-logo {{ height: 28px; }}
  .sr-wordmark {{ font-size: 16px; }}
  .sr-strip {{ gap: 4px 14px; font-size: 12px; }}
  .sr-strip .sr-pill {{ padding: 4px 8px; }}
  div[class*="st-key-sr-panel"] {{ padding: 16px; }}
  .sr-verdict {{ font-size: 24px; }}
  .sr-support {{ font-size: 15px; }}
  .sr-kpi {{ padding: 14px 14px 14px 0; }}
  .sr-kpi:nth-child(2n) {{ padding-left: 14px; }}
  .sr-kpi-value {{ font-size: 26px; }}
  .sr-status > div {{ padding-right: 8px; }}
  .sr-status > div + div {{ padding-left: 12px; }}
  .sr-status-count {{ font-size: 22px; }}
  .sr-hide-sm {{ display: none; }}
  .sr-lead-head {{ font-size: 26px; }}
  .sr-lead-nums {{ grid-template-columns: 1fr; }}
  .sr-row {{ grid-template-columns: 1fr; gap: 6px; }}
  .sr-decisions li {{ grid-template-columns: 1fr; gap: 4px; }}
  .sr-card {{ padding: 16px; }}
  .sr-big {{ font-size: 28px; }}
  .sr-tl li {{ grid-template-columns: 52px 14px minmax(0, 1fr); }}
  .sr-burn-row {{ grid-template-columns: 58px minmax(0, 1fr) 100px; }}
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


def short(pid) -> str:
    return escape(str(pid).removeprefix("PROD-"))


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


def icon(tier: str, s: int = 14) -> str:
    if tier == "Critical":
        body = (f'<circle cx="8" cy="8" r="8" fill="{CRIT}"/><rect x="7" y="3.5" width="2" height="6" rx="1" fill="#fff"/>'
                f'<circle cx="8" cy="12" r="1.1" fill="#fff"/>')
    elif tier == "Warning":
        body = (f'<path d="M8 1.2 L15.2 14.4 H0.8 Z" fill="{WARN}" stroke="{WARN}" stroke-width="1.2" stroke-linejoin="round"/>'
                f'<rect x="7.2" y="5.6" width="1.6" height="4.6" rx="0.8" fill="#12151C"/><circle cx="8" cy="12.2" r="0.9" fill="#12151C"/>')
    elif tier == "Healthy":
        body = (f'<circle cx="8" cy="8" r="8" fill="{GOOD}"/><path d="M4.6 8.3 L7 10.6 L11.4 5.9" stroke="#fff" '
                f'stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')
    else:
        body = (f'<circle cx="8" cy="8" r="8" fill="{NODATA}"/><path d="M6 6.2 A2 2 0 1 1 8.6 8.1 C8.1 8.3 8 8.6 8 9.2" '
                f'stroke="#fff" stroke-width="1.6" fill="none" stroke-linecap="round"/><circle cx="8" cy="11.8" r="1" fill="#fff"/>')
    return svg_img(body, s, s, "0 0 16 16")


def chip(tier: str) -> str:
    return f'<span class="sr-chip" style="background: {SOFT.get(tier, PAGE)}">{icon(tier, 13)}{TIER_LABEL.get(tier, tier)}</span>'


def svg_icon(kind: str, s: int = 15, color: str | None = None) -> str:
    c = color or INK2
    paths = {
        "calendar": f'<rect x="2" y="3.5" width="12" height="10.5" rx="2" stroke="{c}" stroke-width="1.4" fill="none"/>'
                    f'<path d="M2 7 H14 M5.5 2 V5 M10.5 2 V5" stroke="{c}" stroke-width="1.4" stroke-linecap="round"/>',
        "flag": f'<path d="M4 14 V2.5 M4 3 H12 L10.4 5.6 L12 8.2 H4" stroke="{c}" stroke-width="1.4" fill="none" '
                f'stroke-linecap="round" stroke-linejoin="round"/>',
        "sync": f'<path d="M13 8 A5 5 0 1 1 11.5 4.4 M11.8 1.8 V4.6 H9" stroke="{c}" stroke-width="1.4" fill="none" '
                f'stroke-linecap="round" stroke-linejoin="round"/>',
        "folder": f'<path d="M2 4.5 A1.5 1.5 0 0 1 3.5 3 H6.5 L8 4.5 H12.5 A1.5 1.5 0 0 1 14 6 V12 A1.5 1.5 0 0 1 12.5 13.5 '
                  f'H3.5 A1.5 1.5 0 0 1 2 12 Z" stroke="{c}" stroke-width="1.4" fill="none" stroke-linejoin="round"/>',
    }
    return svg_img(paths[kind], s, s, "0 0 16 16")


def segbar(parts, title: str = "") -> str:
    parts = [(v, c) for v, c in parts if v and v > 0]
    total = sum(v for v, _ in parts)
    if not total:
        return ""
    inner = "".join(f'<span style="flex: {v / total:.4f} 1 0; background: {c}"></span>' for v, c in parts)
    return f'<div class="sr-bar" role="img" aria-label="{escape(title)}" title="{escape(title)}">{inner}</div>'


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


def info_strip(as_of: date, P: pd.DataFrame | None, synced: datetime | None, source: str = "") -> str:
    items = [f'<span class="sr-pill">{svg_icon("calendar", 15, INK)}As of {mdy(as_of)}</span>']
    if P is not None:
        pes = period_ends(P)
        if len(pes) == 1:
            items.append(f'<span>{svg_icon("flag")}Budget period ends {mdy(pes[0])}</span>')
        elif pes:
            items.append(f'<span>{svg_icon("flag")}Budget periods end {md(pes[0])} to {mdy(pes[-1])}</span>')
    if synced is not None:
        items.append(f'<span>{svg_icon("sync")}Data synced {md(synced.date())}, {synced:%-I:%M %p} UTC</span>')
    if source:
        items.append(f'<span title="{escape(source)}">{svg_icon("folder")}{escape(source)}</span>')
    return f'<div class="sr-strip">{"".join(items)}</div>'


# --------------------------------------------------------------------------------------
# Derived facts shared by several panels (all read straight from the forecast)
# --------------------------------------------------------------------------------------
def decision(p) -> tuple[date, list[str]] | None:
    """The engine's renew / convert / release decision for a product's contractor roll-offs."""
    if not p["rolloff"]:
        return None
    first = min(r["contract_end_date"] for r in p["rolloff"])
    return first - fe.ROLLOFF_DECISION_LEAD, [r["member_id"] for r in p["rolloff"]]


def at_risk(P: pd.DataFrame) -> pd.DataFrame:
    return P[P["risk_tier"].isin(["Critical", "Warning"])]


# --------------------------------------------------------------------------------------
# Portfolio verdict + headline numbers
# --------------------------------------------------------------------------------------
def verdict_panel(P: pd.DataFrame, K: dict, as_of: date, colors: dict[str, str]) -> str:
    n, n_risk = int(K["product_count"]), int(K["products_at_cliff_risk"])
    pes = period_ends(P)
    pe_txt = md(pes[0]) if len(pes) == 1 else "their budget period ends"
    risk = at_risk(P)
    if n_risk == 0:
        head = f"All {n} products have money past {pe_txt}." if pes else f"No product is at risk across {plural(n, 'product')}."
    else:
        def runs_out_in_period(p) -> bool:
            pe = as_date(p["period_end"])
            return pe is not None and any(d is not None and d < pe for d in
                                          (as_date(p["base_depletion_date"]), as_date(p["slip_depletion_date"])))
        before = all(runs_out_in_period(p) for _, p in risk.iterrows())
        head =f"{n_risk} of {n} products may run out of money {'before' if before else 'near'} {pe_txt}."
    support = []
    first = risk.dropna(subset=["base_depletion_date"]).head(1)
    if len(first):
        p = first.iloc[0]
        support.append(f"{short(p['product_id'])} runs out {md(as_date(p['base_depletion_date']))} at today’s pace.")
    decisions = sorted(d for d in (decision(p) for _, p in P.iterrows()) if d)
    if decisions:
        d0 = decisions[0][0]
        support.append(f"The first decision was due {md(d0)}." if d0 < as_of else f"The first decision is due {md(d0)}.")
    healthy = P[P["risk_tier"] == "Healthy"]
    surplus = healthy["base_gap_at_period_end"].clip(lower=0).sum(skipna=True)
    if len(healthy) and surplus > 0:
        words = ["no", "one", "two", "three", "four", "five", "six"]
        k = words[len(healthy)] if len(healthy) < len(words) else str(len(healthy))
        support.append(f"The {k} healthy product{'s are' if len(healthy) != 1 else ' is'} on track to finish the period "
                       f"{money(surplus)} ahead.")
    nodata = int((P["risk_tier"] == "Insufficient Data").sum())
    if nodata:
        support.append(f"{plural(nodata, 'product')} can’t be assessed until missing data is filled in.")

    risk_names = " and ".join(short(x) for x in risk["product_id"]) if len(risk) <= 2 else f"{len(risk)} at-risk products"
    risk_money = risk["remaining_budget"].sum(skipna=True)
    burn, fte, contr = K["portfolio_weekly_burn"], K["portfolio_fte_weekly_burn"], K["portfolio_contractor_weekly_burn"]
    backlog = float(P["remaining_backlog_points"].sum(skipna=True))
    unfunded = float(K["unfunded_backlog_points"])
    tier_counts = P["risk_tier"].value_counts()
    kpis = [
        ("Money left", money(K["total_remaining_budget"]),
         segbar([(num(p["remaining_budget"]), colors[p["product_id"]]) for _, p in P.iterrows()], "Money left by product"),
         f"{risk_names} hold{'s' if len(risk) == 1 else ''} {money(risk_money)}" if len(risk) else "No product is at risk"),
        ("Spending per week", money(burn),
         segbar([(fte, FTE), (contr, CONTRACTOR)], f"FTE {money(fte)}, contractors {money(contr)}"),
         f"{contr / burn * 100:.0f}% goes to contractors" if burn else "No burn recorded"),
        ("Products at risk", f"{n_risk} of {n}",
         segbar([(1, TIER_COLOR.get(t, NODATA)) for t in P["risk_tier"]], "Products by status"),
         ", ".join(f"{int(tier_counts[t])} {TIER_LABEL[t].lower()}" for t in ("Critical", "Warning", "Insufficient Data")
                   if tier_counts.get(t, 0)) or "None"),
        ("Work that won’t get done", f"{unfunded:,.0f} pts",
         segbar([(backlog - unfunded, BLUE), (unfunded, CRIT)], "Backlog that fits vs. won't fit"),
         f"of {backlog:,.0f} left. {K['slip_unfunded_backlog_points']:,.0f} if work slips."),
    ]
    cells = "".join(f'<div class="sr-kpi"><span class="sr-muted">{lab}</span><span class="sr-kpi-value">{val}</span>'
                    f'{bar}<span class="sr-cap">{cap}</span></div>' for lab, val, bar, cap in kpis)
    right = f'<span class="sr-muted">Budget period ends {mdy(pes[0])}</span>' if len(pes) == 1 else ""
    return (f'{panel_head("Portfolio runway", right)}<p class="sr-verdict">{head}</p>'
            f'<p class="sr-support">{" ".join(support)}</p><div class="sr-kpis">{cells}</div>')


# --------------------------------------------------------------------------------------
# What happens when
# --------------------------------------------------------------------------------------
def _mark(kind: str) -> str:
    if kind == "today":
        return f'<span style="width: 10px; height: 10px; margin-top: 5px; border-radius: 50%; border: 2px solid {BLUE}; box-sizing: border-box"></span>'
    if kind == "decide":
        return f'<span style="width: 12px; height: 12px; margin-top: 4px; border-radius: 50%; background: {ACCENT}"></span>'
    if kind == "end":
        return f'<span style="width: 8px; height: 8px; margin-top: 6px; border-radius: 50%; background: {CONTRACTOR}"></span>'
    if kind in ("Critical", "Warning"):
        return f'<span style="margin-top: 3px; display: flex">{icon(kind, 14)}</span>'
    return f'<span style="width: 11px; height: 11px; margin-top: 4px; border-radius: 3px; background: {INK}"></span>'


def timeline_panel(P: pd.DataFrame, as_of: date, horizon_end: date, limit: int = 12) -> str:
    ev: list[tuple[date, int, str, str, str]] = [(as_of, 0, "today", "", "Today, the forecast date")]
    for _, p in P.iterrows():
        dec = decision(p)
        if dec:
            d, ids = dec
            ev.append((d, 1, "decide", "", f"{short(p['product_id'])} contractors {escape(', '.join(ids))}: renew, convert or release"))
    ends: dict[date, dict] = {}
    for _, p in P.iterrows():
        for r in p["rolloff"]:
            e = ends.setdefault(r["contract_end_date"], {"ids": set(), "products": set()})
            e["ids"].add(r["member_id"])
            e["products"].add(short(p["product_id"]))
    for d, e in ends.items():
        ids = sorted(e["ids"])
        who = ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + " and " + ids[-1]
        ev.append((d, 2, "end", "", f"Contracts end for {escape(who)} ({', '.join(sorted(e['products']))})"))
    for _, p in at_risk(P).iterrows():
        slip, base = as_date(p["slip_depletion_date"]), as_date(p["base_depletion_date"])
        if slip and slip != base:
            ev.append((slip, 3, "Warning", "", f"{short(p['product_id'])} runs out if work slips"))
        if base:
            ev.append((base, 4, p["risk_tier"], "", f"<strong>{short(p['product_id'])} runs out at today’s pace</strong>"))
    for pe in period_ends(P):
        ev.append((pe, 5, "period", "", "<strong>Budget period ends</strong>"))
    ev = sorted((e for e in ev if e[0] <= horizon_end), key=lambda e: (e[0], e[1]))
    hidden = max(0, len(ev) - limit)
    ev = ev[:limit]
    items = []
    for i, (d, _, kind, _, text) in enumerate(ev):
        tag = ""
        if kind == "decide":
            days = (d - as_of).days
            tag = (f'<span class="sr-tl-tag sr-overdue">Decision, overdue by {plural(-days, "day")}</span>' if days < 0 else
                   f'<span class="sr-tl-tag">Decision, due {"today" if days == 0 else "in " + plural(days, "day")}</span>')
            text = f"<strong>{text}</strong>"
        rail = "" if i == len(ev) - 1 else "<i></i>"
        color = f' style="color: {INK2}"' if kind == "today" else ""
        items.append(f'<li><span class="sr-tl-date"{color}>{md(d)}</span><span class="sr-tl-rail" aria-hidden="true">'
                     f'{_mark(kind)}{rail}</span><span class="sr-tl-body"{color}>{tag}<span>{text}</span></span></li>')
    more = f'<p class="sr-cap" style="margin: 12px 0 0">{hidden} more in the Products tab.</p>' if hidden else ""
    right = f'<span class="sr-muted">Through {md(ev[-1][0])}</span>' if ev else ""
    return f'{panel_head("What happens when", right)}<ol class="sr-tl">{"".join(items)}</ol>{more}'


# --------------------------------------------------------------------------------------
# Products
# --------------------------------------------------------------------------------------
def status_summary(P: pd.DataFrame) -> str:
    total = float(P["remaining_budget"].sum(skipna=True)) or 0.0
    tiers = [t for t in TIERS if t != "Insufficient Data" or (P["risk_tier"] == t).any()]
    cols = []
    for tier in tiers:
        sub = P[P["risk_tier"] == tier]
        left = float(sub["remaining_budget"].sum(skipna=True))
        share = left / total * 100 if total else 0
        cols.append(f'<div><span class="sr-muted" style="display: inline-flex; align-items: center; gap: 6px">{icon(tier, 13)}'
                    f'{TIER_LABEL[tier]}</span><span class="sr-status-count">{len(sub)}<span class="sr-hide-sm"> '
                    f'{"product" if len(sub) == 1 else "products"}</span></span>'
                    f'<div class="sr-track" style="background: {SOFT[tier]}"><div style="width: {max(share, 2 if len(sub) else 0):.1f}%; '
                    f'background: {TIER_COLOR[tier]}"></div></div>'
                    f'<span class="sr-cap">{money(left)} left<span class="sr-hide-sm">, {share:.0f}% of the total</span></span></div>')
    return f'<div class="sr-status" style="--n: {len(tiers)}">{"".join(cols)}</div>'


def meter_legend(buffer_weeks: float, pe_label: str) -> str:
    def sw(c):
        return f'<span class="sr-sw" style="background: {c}" aria-hidden="true"></span>'
    return (f'<div class="sr-legend"><span>{sw(BLUE)}Budget covers</span><span>{sw(CRIT)}Runs out before {pe_label}</span>'
            f'<span>{sw(WARN)}Runs out in the {buffer_weeks:g}-week buffer</span><span>{sw(COVERED_AFTER)}Covered after {pe_label}</span></div>')


def meter(p, as_of: date, buffer_weeks: float) -> str:
    pe = as_date(p["period_end"])
    if pe is None or pe <= as_of:
        return ""
    end = pe + timedelta(weeks=buffer_weeks)
    n_days, pe_idx = (end - as_of).days, (pe - as_of).days
    dep = as_date(p["base_depletion_date"])
    dep_idx = n_days if dep is None else max(0, min((dep - as_of).days, n_days))
    covered_in = min(dep_idx, pe_idx)
    segs = [(covered_in, BLUE), (pe_idx - covered_in, CRIT), (max(0, dep_idx - pe_idx), COVERED_AFTER),
            (n_days - max(dep_idx, pe_idx), WARN)]
    bar = "".join(f'<span style="flex: {d} 1 0; background: {c}"></span>' for d, c in segs if d > 0)
    pct = pe_idx / n_days * 100 if n_days else 0
    aria = f"{short(p['product_id'])}: budget covers {covered_in} of the {pe_idx} days to {md(pe)}"
    return (f'<div role="img" aria-label="{aria}" style="display: flex; flex-direction: column; gap: 6px">'
            f'<div style="position: relative; padding-top: 10px">'
            + svg_img(f'<path d="M0.5 0.5 H9.5 L5 6.5 Z" fill="{INK}" stroke="{INK}" stroke-linejoin="round"/>', 10, 7,
                      "0 0 10 7", f" position: absolute; top: 0; left: calc({pct:.2f}% - 5px);") +
            f'<div class="sr-meter-bar" aria-hidden="true">{bar}</div></div>'
            f'<div class="sr-meter-axis" aria-hidden="true"><span style="left: 0">Today</span>'
            f'<span style="left: {pct:.2f}%; transform: translateX(-50%); color: {INK}; font-weight: 500">{md(pe)}</span>'
            f'<span style="right: 0">{md(end)}</span></div></div>')


def product_card(p, as_of: date, buffer_weeks: float) -> str:
    tier = p["risk_tier"]
    pe, dep, slip = as_date(p["period_end"]), as_date(p["base_depletion_date"]), as_date(p["slip_depletion_date"])
    gap = num(p["base_gap_at_period_end"])
    if tier == "Insufficient Data":
        big_label, big, sub = "Runway", "Not enough data", escape(str(p["risk_reason"]))
    elif tier == "Healthy":
        big_label, big = "Lasts to", md(dep) if dep else f"Past {md(pe)}"
        sub = f"{money(gap)} left at {md(pe)}" if gap is not None and pe else ""
    else:
        big_label, big = "Runs out", md(dep) if dep else "n/a"
        sub = ""
        if dep and pe:
            d = (pe - dep).days
            sub = f"{plural(abs(d), 'day')} {'before' if d >= 0 else 'after'} {md(pe)}"
    deliver, backlog = num(p["base_deliverable_points"]), num(p["remaining_backlog_points"])
    if deliver is None or backlog is None:
        fits = "n/a"
    else:
        fits = f"All {backlog:.0f} pts" if deliver >= backlog else f"{deliver:.0f} of {backlog:.0f} pts"
    share = num(p["contractor_share_pct"])
    facts = [("If work slips", f"Runs out {md(slip)}" if slip else "n/a"), ("Weekly burn", money(p["base_weekly_burn"])),
             ("Contractors", f"{share:.0f}% of burn" if share is not None else "n/a"), ("Backlog that fits", fits)]
    due = as_date(p.get("target_release_date"))
    if due is not None:
        status = p.get("schedule_status")
        kind = " (hard)" if p.get("deadline_type") == "Hard" else ""
        facts += [("Due", f"{md(due)}{kind}"),
                  ("Schedule", status if status in ("Late", "At risk", "On track") else "Can’t estimate")]
    facts_html = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in facts)
    note = ""
    dec = decision(p)
    if dec:
        d, ids = dec
        txt = f"Renew, convert or release {plural(len(ids), 'contractor')}."
        base_gap, slip_gap = gap, num(p["slip_gap_at_period_end"])
        if base_gap is not None and base_gap < 0:
            txt += f" Bridge needed: {money(-base_gap)}" + (f", or {money(-slip_gap)} if work slips." if slip_gap is not None else ".")
        elif slip_gap is not None and slip_gap < 0:
            txt += f" Contingency if work slips: {money(-slip_gap)}."
        when = f"Decide by {md(d)}" if d >= as_of else f"Decision overdue since {md(d)}"
        note = (f'<div class="sr-note" style="background: {ACCENT_SOFT}"><i style="background: {ACCENT}"></i><span>'
                f'<strong style="color: {ACCENT_TEXT if d >= as_of else CRIT_TEXT}">{when}.</strong> {txt}</span></div>')
    elif tier == "Healthy" and gap is not None and gap > 0:
        note = (f'<div class="sr-note" style="background: {SOFT["Healthy"]}"><i style="background: {GOOD}"></i><span>'
                f'<strong>Surplus.</strong> Confirm carry-over rules, or move it to an at-risk product.</span></div>')
    return (f'<article class="sr-card"><div class="sr-card-head"><div style="min-width: 0"><h3>{short(p["product_id"])}</h3>'
            f'<span class="sr-muted">{escape(str(p["product_name"]))}</span></div>{chip(tier)}</div>'
            f'<div><span class="sr-muted">{big_label}</span><div class="sr-big">{big}</div>'
            f'<div class="sr-muted" style="margin-top: 4px">{sub}</div></div>'
            f'<dl class="sr-facts">{facts_html}</dl>{meter(p, as_of, buffer_weeks)}{note}</article>')


def product_cards(P: pd.DataFrame, as_of: date, buffer_weeks: float) -> str:
    if P.empty:
        return '<div class="sr-empty">No products match this filter.</div>'
    return f'<div class="sr-cards">{"".join(product_card(p, as_of, buffer_weeks) for _, p in P.iterrows())}</div>'


# --------------------------------------------------------------------------------------
# Weekly burn
# --------------------------------------------------------------------------------------
def burn_panel(P: pd.DataFrame, K: dict) -> str:
    totals = (P["fte_weekly_burn"].fillna(0) + P["contractor_weekly_burn"].fillna(0))
    mx = float(totals.max()) if len(totals) else 0.0
    rows = []
    for _, p in P.iterrows():
        f, c = num(p["fte_weekly_burn"]) or 0.0, num(p["contractor_weekly_burn"]) or 0.0
        segs = ""
        if mx and f > 0:
            segs += f'<span style="width: {f / mx * 100:.1f}%; background: {FTE}" title="FTE {money(f)} a week"></span>'
        if mx and c > 0:
            segs += f'<span style="width: {c / mx * 100:.1f}%; background: {CONTRACTOR}" title="Contractors {money(c)} a week"></span>'
        share = num(p["contractor_share_pct"])
        rows.append(f'<div class="sr-burn-row"><span style="font-size: 14px; font-weight: 600">{short(p["product_id"])}</span>'
                    f'<div class="sr-burn-bar">{segs}</div><span class="sr-burn-val">'
                    f'<span style="font-size: 14px; font-weight: 600">{money(p["base_weekly_burn"])}</span>'
                    f'<span class="sr-cap">{f"{share:.0f}% contractors" if share is not None else "n/a"}</span></span></div>')
    legend = (f'<div class="sr-chart-legend" style="margin-top: 14px"><span><span class="sr-box" style="background: {FTE}; width: 10px; height: 10px; border-radius: 3px"></span>FTE</span>'
              f'<span><span class="sr-box" style="background: {CONTRACTOR}; width: 10px; height: 10px; border-radius: 3px"></span>Contractors</span></div>')
    takeaway = ""
    ro = P[P["rolloff"].map(bool)]
    if len(ro):
        top = ro.loc[ro["contractor_share_pct"].fillna(0).idxmax()]
        last_end = max(r["contract_end_date"] for r in top["rolloff"])
        shares = [r["share_of_burn_pct"] for r in top["rolloff"] if num(r["share_of_burn_pct"]) is not None]
        pid = short(top["product_id"])
        takeaway = (f'<p class="sr-takeaway">{svg_icon("flag", 15, INK)}<span>{plural(len(top["rolloff"]), pid + " contractor")} '
                    f'{"leaves" if len(top["rolloff"]) == 1 else "leave"} by {md(last_end)}'
                    + (f". Together they are {sum(shares):.0f}% of {pid}’s weekly burn." if shares else ".") + "</span></p>")
    right = f'<span class="sr-muted">{money(K["portfolio_weekly_burn"])} a week in total</span>'
    return f'{panel_head("Weekly burn", right)}{legend}<div class="sr-burn">{"".join(rows)}</div>{takeaway}'


# --------------------------------------------------------------------------------------
# Runway chart (Plotly: hover crosshair and tooltip, like the mockup's pinned tooltip)
# --------------------------------------------------------------------------------------
def _nice_step(span: float) -> float:
    if span <= 0:
        return 1.0
    raw = span / 4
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


def chart_legend() -> str:
    check = svg_img('<path d="M2 5.2 L4.2 7.3 L8 3" stroke="#fff" stroke-width="1.6" fill="none" stroke-linecap="round" '
                    'stroke-linejoin="round"/>', 10, 10, "0 0 10 10")
    def box(c: str) -> str:
        return f'<span class="sr-box" style="background: {c}">{check}</span>'

    def line(dash: str) -> str:
        return svg_img(f'<line x1="0" y1="2" x2="20" y2="2" stroke="{INK}" stroke-width="2" stroke-dasharray="{dash}"/>',
                       20, 4, "0 0 20 4")

    return (f'<div class="sr-chart-legend"><span>{box(CRIT)}Critical</span><span>{box(WARN_LINE)}Warning</span>'
            f'<span>{box(GOOD)}Healthy</span><span>{line("none")}Normal pace</span>'
            f'<span>{line("4 3")}If work slips</span></div>')


def runway_figure(traj: pd.DataFrame, P: pd.DataFrame, colors: dict[str, str], as_of: date, chart_end: date,
                  buffer_weeks: float, show_slip: bool, height: int = 340) -> go.Figure:
    fig = go.Figure()
    pes = period_ends(P)
    for pe in pes:
        fig.add_vrect(x0=pe, x1=min(pe + timedelta(weeks=buffer_weeks), chart_end), fillcolor=BAND, line_width=0, layer="below")
        fig.add_vline(x=pe, line_width=1.25, line_dash="dot", line_color=PERIOD_LINE)
        fig.add_annotation(x=pe, y=1, yref="paper", text=f"<b>{md(pe)}</b>", showarrow=False, yanchor="bottom",
                           font=dict(size=11, color=PERIOD_LINE))
    if len(pes) == 1 and buffer_weeks:
        # Inside the shaded band, so it never collides with the period-end label on narrow screens.
        fig.add_annotation(x=pes[0], y=1, yref="paper", text=f"{buffer_weeks:g}-week buffer", showarrow=False,
                           xanchor="left", yanchor="top", xshift=6, yshift=-4, font=dict(size=11, color=INK2))

    def points(pid: str, scen: str, dep: date | None):
        d = traj[(traj["product_id"] == pid) & (traj["scenario"] == scen)] if not traj.empty else traj
        if d.empty:
            return [], []
        d = d.sort_values("date")
        xs, ys = [], []
        for r in d.itertuples():
            if dep is not None and r.date >= dep:
                break
            xs.append(r.date)
            ys.append(r.remaining_budget)
        if dep is not None and dep <= chart_end:
            xs.append(dep)
            ys.append(0.0)
        return xs, ys

    ymax = 0.0
    ordered = list(P.itertuples(index=False))[::-1]          # healthy first, so at-risk lines draw on top
    for p in ordered:
        if show_slip and p.risk_tier in ("Critical", "Warning"):
            xs, ys = points(p.product_id, "Slip", as_date(p.slip_depletion_date))
            if xs:
                fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", name=f"{short(p.product_id)} if work slips",
                                         line=dict(color=colors[p.product_id], width=1.75, dash="dash"),
                                         hovertemplate=f"{short(p.product_id)} if work slips  %{{y:$,.0f}}<extra></extra>"))
    for p in ordered:
        xs, ys = points(p.product_id, "Base", as_date(p.base_depletion_date))
        if not xs:
            continue
        ymax = max(ymax, max(ys))
        risky = p.risk_tier in ("Critical", "Warning")
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", name=short(p.product_id),
                                 line=dict(color=colors[p.product_id], width=2.5 if risky else 2),
                                 hovertemplate=f"<b>{short(p.product_id)}</b>  %{{y:$,.0f}}<extra></extra>"))
        fig.add_annotation(x=xs[0], y=ys[0], text=f"<b>{short(p.product_id)}</b>", showarrow=False, xanchor="left",
                           yanchor="bottom", xshift=4, font=dict(size=12, color=INK), bgcolor=LABEL_BG)
        dep = as_date(p.base_depletion_date)
        if risky and dep is not None and dep <= chart_end:
            fig.add_trace(go.Scatter(x=[dep], y=[0], mode="markers", showlegend=False, hoverinfo="skip",
                                     marker=dict(size=10, color=colors[p.product_id], line=dict(width=2, color=SURFACE))))
    step = _nice_step(ymax)
    top = max(ymax * 1.06, step)
    ticks = [i * step for i in range(int(top // step) + 1)]
    grid = dict(gridcolor=GRID, griddash="dot", zeroline=False, showline=False)
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=28, b=8), showlegend=False, hovermode="x unified",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, size=12, color=INK2),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=LINE, font=dict(family=FONT, size=13, color=INK)),
        xaxis=dict(range=[as_of, chart_end], hoverformat="%b %-d, %Y", tickformat="%b %-d", showgrid=False, automargin=True,
                   showline=True, linecolor=AXIS, ticks="", showspikes=True, spikemode="across", spikecolor=INK2,
                   spikethickness=1, spikedash="dot"),
        yaxis=dict(range=[0, top], tickvals=ticks, ticktext=[_money_tick(t) for t in ticks], automargin=True, **grid),
    )
    return fig


# --------------------------------------------------------------------------------------
# Leadership view: one sentence, the decisions, one plain row per product
# --------------------------------------------------------------------------------------
def headline(P: pd.DataFrame, K: dict) -> str:
    n, n_risk = int(K["product_count"]), int(K["products_at_cliff_risk"])
    pes = period_ends(P)
    when = md(pes[0]) if len(pes) == 1 else "their budget period ends"
    if n_risk == 0:
        return f"All {n} products have enough money to reach {when}."
    return f"{n_risk} of {n} products may run out of money before {when}."


def schedule_line(P: pd.DataFrame, K: dict) -> str:
    """One sentence on due dates, or '' when no product has one."""
    n = int(K.get("products_with_due_date", 0) or 0)
    if not n:
        return ""
    late, risk = int(K["products_late"]), int(K["products_schedule_at_risk"])
    if not late and not risk:
        return f"All {plural(n, 'product')} with a due date should finish on time."
    bits = []
    if late:
        bits.append(f"{plural(late, 'product')} will miss {'its' if late == 1 else 'their'} due date")
    if risk:
        bits.append(f"{risk} more {'is' if risk == 1 else 'are'} late if work slips")
    return "; ".join(bits).capitalize() + "."


def schedule_text(p) -> str:
    """Short schedule phrase for a product row or card ('' with no due date)."""
    due, status = as_date(p.get("target_release_date")), p.get("schedule_status")
    if due is None:
        return ""
    kind = "hard deadline" if p.get("deadline_type") == "Hard" else "due"
    if status == "Late":
        return f"{kind.capitalize()} {md(due)}: {fe_weeks(p['base_schedule_variance_days'])} late at today’s pace."
    if status == "At risk":
        return f"{kind.capitalize()} {md(due)}: on time, but {fe_weeks(p['slip_schedule_variance_days'])} late if work slips."
    if status == "On track":
        return f"{kind.capitalize()} {md(due)}: on track (finishes {md(as_date(p['base_completion_date']))})."
    return f"{kind.capitalize()} {md(due)}: finish date can’t be estimated yet."


def fe_weeks(days) -> str:
    days = abs(int(days or 0))
    if days < 7:
        return plural(days, "day")
    w = round(days / 7)
    return f"~{plural(w, 'week')}"


def decisions(P: pd.DataFrame, as_of: date) -> list[tuple[date | None, str]]:
    """Dated leadership decisions, straight from the forecast. Undated ones sort last."""
    out: list[tuple[date | None, str]] = []
    for _, p in P.iterrows():
        pid = short(p["product_id"])
        dec = decision(p)
        if dec:
            d, ids = dec
            out.append((d, f"Renew, convert or release {plural(len(ids), 'contractor')} on {pid} "
                           f"({escape(', '.join(ids))})."))
        base_gap, slip_gap = num(p["base_gap_at_period_end"]), num(p["slip_gap_at_period_end"])
        dep, slip = as_date(p["base_depletion_date"]), as_date(p["slip_depletion_date"])
        if p["risk_tier"] == "Critical" and base_gap is not None and base_gap < 0:
            out.append((dep, f"Approve {money(-base_gap)} to keep {pid} running to the period end, "
                             f"or plan a controlled wind-down."))
        elif p["risk_tier"] == "Warning" and slip_gap is not None and slip_gap < 0:
            out.append((slip, f"Set aside {money(-slip_gap)} for {pid} in case work slips."))
        due, status = as_date(p.get("target_release_date")), p.get("schedule_status")
        hard = p.get("deadline_type") == "Hard"
        if due is not None and status == "Late":
            cut = num(p.get("points_to_cut_for_due_date"))
            fix = f"Cut about {cut:.0f} points of scope" if cut else "Re-plan the scope"
            out.append((as_of, f"{pid} misses its {'hard ' if hard else ''}{md(due)} due date by "
                               f"{fe_weeks(p['base_schedule_variance_days'])}. {fix}, or "
                               f"{'add capacity' if hard else 'move the date'}."))
        elif due is not None and status == "At risk":
            out.append((None, f"{pid} is on time for {md(due)} only if work doesn’t slip "
                              f"({fe_weeks(p['slip_schedule_variance_days'])} late if it does). Put must-haves first"
                              f"{', and hold back contingency capacity' if hard else ''}."))
    healthy = P[P["risk_tier"] == "Healthy"]
    surplus = healthy["base_gap_at_period_end"].clip(lower=0).sum(skipna=True)
    pes = period_ends(P)
    if len(healthy) and surplus > 0:
        out.append((pes[-1] if pes else None, f"Decide where the {money(surplus)} left over in healthy products goes: "
                                               f"carry it over or move it to an at-risk product."))
    return sorted(out, key=lambda x: (x[0] is None, x[0] or date.max))


def leadership_top(P: pd.DataFrame, K: dict, as_of: date) -> str:
    decs = decisions(P, as_of)
    first = next((d for d, _ in decs if d is not None), None)
    risk = at_risk(P)
    nums = [
        ("Money left", money(K["total_remaining_budget"])),
        ("Products at risk", f"{int(K['products_at_cliff_risk'])} of {int(K['product_count'])}"),
        ("First decision due", ("overdue" if first < as_of else "Today" if first == as_of else md(first))
         if first else "None"),
    ]
    cells = "".join(f'<div class="sr-lead-num"><span class="sr-muted">{k}</span><b>{v}</b></div>' for k, v in nums)
    sub = ""
    if len(risk):
        sub = (f'<p class="sr-support">At-risk: {", ".join(short(x) for x in risk["product_id"])}. '
               f'Decisions and dates are below.</p>')
    sched = schedule_line(P, K)
    if sched:
        sub += f'<p class="sr-support">{sched}</p>'

    return f'{panel_head("The headline")}<p class="sr-lead-head">{headline(P, K)}</p>{sub}<div class="sr-lead-nums">{cells}</div>'


def decisions_panel(P: pd.DataFrame, as_of: date) -> str:
    decs = decisions(P, as_of)
    if not decs:
        return f'{panel_head("Decisions needed")}<p class="sr-support">No decisions are needed right now.</p>'
    items = []
    for d, what in decs:
        late = d is not None and d < as_of
        when = "Overdue" if late else ("Today" if d == as_of else f"By {md(d)}" if d else "Soon")
        items.append(f'<li><span class="sr-when{" sr-late" if late else ""}">{when}</span><span class="sr-what">{what}</span></li>')
    right = '<span class="sr-muted">Soonest first</span>'
    return f'{panel_head("Decisions needed", right)}<ol class="sr-decisions">{"".join(items)}</ol>'


def product_rows(P: pd.DataFrame) -> str:
    rows = []
    for _, p in P.iterrows():
        tier, pid = p["risk_tier"], short(p["product_id"])
        pe, dep, slip = as_date(p["period_end"]), as_date(p["base_depletion_date"]), as_date(p["slip_depletion_date"])
        gap, slip_gap = num(p["base_gap_at_period_end"]), num(p["slip_gap_at_period_end"])
        if tier == "Insufficient Data":
            date_txt, say = "Can’t tell yet", "Some inputs are missing, so this product can’t be assessed. See the Changes tab."
        elif tier == "Critical":
            date_txt = f"Runs out {md(dep)}"
            days = (pe - dep).days if pe and dep else None
            say = (f"Runs out {plural(days, 'day')} before {md(pe)}. Needs {money(-gap)} more, or a controlled wind-down."
                   if days is not None and gap is not None and gap < 0 else "Runs out before the period ends.")
        elif tier == "Warning":
            date_txt = f"Runs out {md(dep)}" if dep else "At risk"
            say = (f"Fine at today’s pace, but runs out {md(slip)} if work slips"
                   + (f" ({money(-slip_gap)} short)." if slip_gap is not None and slip_gap < 0 else ".")
                   if slip and pe and slip < pe else "Runs out soon after the period ends.")
        else:
            date_txt = f"Funded to {md(dep)}" if dep else f"Funded past {md(pe)}"
            say = f"On track, with {money(gap)} left at {md(pe)}." if gap is not None and pe else "On track."
        sched = schedule_text(p)
        sched_html = f'<div class="sr-row-say">{sched}</div>' if sched else ""
        rows.append(f'<div class="sr-row"><div>{chip(tier)}</div><div class="sr-row-name"><b>{pid}</b>'
                    f'<span class="sr-muted">{escape(str(p["product_name"]))}</span></div>'
                    f'<div><div class="sr-row-date">{date_txt}</div><div class="sr-row-say">{say}</div>'
                    f'{sched_html}</div></div>')
    right = '<span class="sr-muted">Riskiest first</span>'
    return f'{panel_head("Products at a glance", right)}<div class="sr-rows">{"".join(rows)}</div>'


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
spreadsheet, brief and summary for your company at any time: **Reports tab → Delete my company's data**.
To have your sign-in removed as well, contact us and we'll do it.

### Cookies

We use cookies only to keep you signed in and to protect the site against forged requests.
We don't use advertising or tracking cookies. The hosting provider may keep standard technical logs
and usage statistics under its own policy.

### Changes and contact

If this policy changes, we'll update the date at the top. Questions or deletion requests: {contact}.
"""
