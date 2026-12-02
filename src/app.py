"""SprintRunway AI — Streamlit dashboard.

Run:  streamlit run src/app.py

All math lives in forecast_engine; the look (CSS, HTML pieces, runway chart) lives in ui.
This file only handles controls, caching and layout.
Full names appear here (local only); exports use member_id.

Public demo (e.g. Streamlit Community Cloud): set SPRINTRUNWAY_DEMO=1 as an environment variable
or secret. The app is then locked to the bundled sample data, and controls that read or write the
server's filesystem are hidden.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

import ai_summary as ai
import forecast_engine as fe
import ui

st.set_page_config(page_title="SprintRunway", page_icon="📉", layout="wide", initial_sidebar_state="collapsed")
st.html(ui.CSS)

DEFAULT_AS_OF = date(2026, 11, 21)
REPO_URL = "https://github.com/jmfaust76/sprint-runway-mvp"
TIER_TABLE_LABEL = {"Critical": "🔴 Critical", "Warning": "🟠 Warning", "Healthy": "🟢 Healthy",
                    "Insufficient Data": "🟣 No data"}
TIER_MD = {"Critical": ":red[:material/error:]", "Warning": ":orange[:material/warning:]",
           "Healthy": ":green[:material/check_circle:]", "Insufficient Data": ":violet[:material/help:]"}


def _demo_mode() -> bool:
    """True when SPRINTRUNWAY_DEMO is set to 1/true/yes/on (environment variable first, then st.secrets)."""
    raw = os.environ.get("SPRINTRUNWAY_DEMO")
    if raw is None:
        try:
            raw = st.secrets.get("SPRINTRUNWAY_DEMO")
        except Exception:  # no secrets file (normal for local runs)
            raw = None
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


DEMO_MODE = _demo_mode()

# One folder per client (one .xlsx workbook or the three CSVs), kept outside the repo.
CLIENTS_DIR = Path(os.environ.get("SPRINTRUNWAY_CLIENTS_DIR", "~/sprintrunway-clients")).expanduser()
SAMPLE_CHOICE, CUSTOM_CHOICE = "Sample data", "Custom folder…"


def _inside_repo(path: Path) -> bool:
    """Anything inside the project folder can be committed and pushed to the public repo."""
    return path.expanduser().resolve().is_relative_to(fe.PROJECT_ROOT.resolve())


def _client_folders() -> list[str]:
    if _inside_repo(CLIENTS_DIR) or not CLIENTS_DIR.is_dir():
        return []
    return sorted(p.name for p in CLIENTS_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))


# --------------------------------------------------------------------------------------
# Cached data access — keyed on file mtimes so CSV edits refresh automatically
# --------------------------------------------------------------------------------------
def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner="Loading inputs & forecasting…")
def cached_forecast(data_dir: str, output_dir: str, input_mtimes: tuple, snapshot_mtime: float, cfg_items: tuple):
    cfg = fe.ForecastConfig(**dict(cfg_items))
    bundle = fe.load_all(fe.resolve_source(data_dir), cfg)
    result = fe.run_forecast(bundle, cfg, Path(output_dir))
    return bundle, result


@st.cache_data(show_spinner=False)
def cached_trajectories(data_dir: str, output_dir: str, input_mtimes: tuple, snapshot_mtime: float,
                        cfg_items: tuple, end_date: date) -> pd.DataFrame:
    bundle, result = cached_forecast(data_dir, output_dir, input_mtimes, snapshot_mtime, cfg_items)
    return fe.budget_trajectories(bundle, result, end_date)


# --------------------------------------------------------------------------------------
# Top bar — brand, client, scenario, Write reports
# --------------------------------------------------------------------------------------
write_clicked = False
with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="sr-topbar"):
    st.html(ui.brand(), width="content")
    if DEMO_MODE:
        st.html('<span class="sr-chip" style="background: #eef5fd">Demo with sample data</span>', width="content")
        choice = SAMPLE_CHOICE
    else:
        clients = _client_folders()
        choice = st.selectbox("Client", [SAMPLE_CHOICE, *clients, CUSTOM_CHOICE], key="client",
                              label_visibility="collapsed", width=240,
                              help=f"Each folder in {CLIENTS_DIR} is one client, holding one .xlsx workbook "
                                   "or the three CSVs.")
    # Scenario controls apply to every tab.
    with st.popover("Scenario", icon=":material/tune:", key="scenario"):
        as_of = st.date_input("As-of date", value=DEFAULT_AS_OF, key="as_of")
        buffer_weeks = st.slider("Cliff buffer (weeks)", 0, 12, 4, key="buffer_weeks")
        slip_mult = st.slider("Slip / rework burn multiplier", 1.00, 2.00, 1.20, 0.05, format="%.2fx", key="slip_mult")
        with st.expander("Advanced assumptions"):
            slip_drag = st.slider("Slip: extra carryover/rework drag", 0, 100, 20, 5, format="+%d%%", key="slip_drag") / 100
            opt_uplift = st.slider("Optimistic: velocity uplift", 0, 50, 10, 1, format="+%d%%", key="opt_uplift") / 100
            opt_drag = st.slider("Optimistic: drag reduction", 0, 100, 50, 5, format="-%d%%", key="opt_drag") / 100
        honor = st.toggle("Honor Contract End Dates", value=False, key="honor",
                          help="Drop contractor burn after contract_end_date. Velocity is not reduced, "
                               "so scope fit becomes an upper bound.")
        if st.button("Reload data", icon=":material/refresh:", key="reload"):
            st.cache_data.clear()
    if not DEMO_MODE:
        write_clicked = st.button("Write reports", type="primary", key="write_reports",
                                  help="Save the Markdown brief and forecast CSV for this client. "
                                       "Exports use member IDs only, never names.")

if DEMO_MODE or choice == SAMPLE_CHOICE:
    data_dir, client_name = fe.DEFAULT_DATA_DIR, SAMPLE_CHOICE
elif choice == CUSTOM_CHOICE:
    data_dir = Path(st.text_input("Folder or .xlsx file", str(fe.DEFAULT_DATA_DIR), key="custom_dir")).expanduser()
    client_name = data_dir.stem if data_dir.suffix.lower() == ".xlsx" else data_dir.name
    if _inside_repo(data_dir) and data_dir.resolve() != fe.DEFAULT_DATA_DIR.resolve():
        st.warning("This location is inside the project repo. Anything saved here can be committed "
                   "and pushed to the public GitHub repo.")
else:
    data_dir, client_name = CLIENTS_DIR / choice, choice
if not DEMO_MODE and _inside_repo(CLIENTS_DIR):
    st.warning(f"The clients folder ({CLIENTS_DIR}) is inside the project repo, so it's ignored. "
               "Move it outside the repo so client data can't be committed or pushed.")
output_dir = fe.default_output_dir(data_dir)

# --------------------------------------------------------------------------------------
# Info strip (filled in once the forecast has loaded)
# --------------------------------------------------------------------------------------
with st.container(key="sr-strip"):
    strip_slot = st.empty()

cfg = fe.ForecastConfig(as_of_date=as_of, cliff_buffer_weeks=float(buffer_weeks), slip_cost_multiplier=slip_mult,
                        slip_drag_increase=slip_drag, optimistic_velocity_uplift=opt_uplift,
                        optimistic_drag_reduction=opt_drag, honor_contract_end_dates=honor)
cfg_items = tuple(sorted(fe.asdict(cfg).items()))

try:
    src = fe.resolve_source(data_dir)
    mtimes = src.file_mtimes()
    snap_mtime = _mtime(output_dir / fe.SNAPSHOT_FILENAME)
    bundle, result = cached_forecast(str(data_dir), str(output_dir), mtimes, snap_mtime, cfg_items)
except (fe.InputSourceError, FileNotFoundError) as exc:
    strip_slot.html(ui.info_strip(as_of, None, None))
    st.error(f"**Can't load {client_name}:** {exc}")
    st.stop()
P, K = result.products, result.kpis

synced = [t for t in P["last_synced_utc"] if t is not None and not pd.isna(t)]
strip_slot.html(ui.info_strip(as_of, P, max(synced) if synced else None))

if DEMO_MODE:
    st.info(f"**Demo with fictional sample data.** To use your own data, run SprintRunway locally; "
            f"see the [README on GitHub]({REPO_URL}).", icon=":material/science:")
if result.freshness_warnings or result.issues:
    n_notes = len(result.freshness_warnings) + len(result.issues)
    st.warning(f"**Data needs attention:** {n_notes} note{'s' if n_notes != 1 else ''} about the inputs. "
               "See the Changes tab.", icon=":material/warning:")

# Claude-written summary: only ever requested when someone clicks the button; saved per client and scenario.
summary_hash = ai.facts_hash(ai.build_facts(result))
summary_path = ai.DEMO_SUMMARY_PATH if DEMO_MODE else output_dir / ai.SUMMARY_FILENAME
summary = st.session_state.get(f"ai_summary_{summary_hash}") or ai.load_summary(summary_path, summary_hash)
summary_text = summary.text if summary else None

if write_clicked:
    paths = fe.write_outputs(result, bundle, output_dir, summary_text)
    st.toast(f"Saved {paths['report'].name} and {paths['forecast'].name} to {output_dir}", icon=":material/check_circle:")

colors = ui.product_colors(P)
pes = ui.period_ends(P)
latest_pe = pes[-1] if pes else as_of + timedelta(days=60)
chart_end = latest_pe + timedelta(weeks=max(buffer_weeks, 1))

tab_overview, tab_products, tab_changes, tab_reports = st.tabs(["Overview", "Products", "Changes", "Reports"])


def _write_summary() -> None:
    with st.spinner("Claude is writing the summary…"):
        try:
            new = ai.write_summary(result)
        except ai.SummaryError as exc:
            st.error(str(exc), icon=":material/error:")
            return
    if new.ok:
        ai.save_summary(new, summary_path)
        st.session_state[f"ai_summary_{summary_hash}"] = new
        st.session_state.pop(f"ai_rejected_{summary_hash}", None)
    else:
        st.session_state[f"ai_rejected_{summary_hash}"] = new
    st.rerun()


def summary_panel() -> None:
    with st.container(key="sr-panel-summary"):
        right = ('<span class="sr-muted">Written by Claude, every number checked against this forecast</span>'
                 if summary else "")
        st.html(ui.panel_head("Executive summary", right))
        rejected = st.session_state.get(f"ai_rejected_{summary_hash}")
        if rejected:
            st.warning("Claude's latest draft used numbers or dates that aren't in this forecast, so it wasn't used: "
                       + "; ".join(rejected.problems[:4]), icon=":material/rule:")
        if summary:
            st.markdown(summary.text)
            if not DEMO_MODE and st.button("Rewrite", type="tertiary", icon=":material/refresh:", key="ai_rewrite"):
                _write_summary()
        elif DEMO_MODE:
            st.caption("The demo shows a Claude-written summary for the default scenario. Reset the Scenario "
                       "controls to see it.")
        elif not ai.api_key_available():
            st.caption("Claude can write a short plain-English summary of this forecast for your exec readout. "
                       "To turn it on, add ANTHROPIC_API_KEY to a .env file in the project folder, then restart "
                       "the dashboard.")
        else:
            st.caption("Sends this forecast's results to Anthropic's API: product names, dollar amounts, dates and "
                       "member IDs, never personal names. Each summary uses a few cents of your API credits.")
            if st.button("Write summary with Claude", icon=":material/auto_awesome:", key="ai_write"):
                _write_summary()


# --------------------------------------------------------------------------------------
# Overview — the exec readout
# --------------------------------------------------------------------------------------
with tab_overview:
    summary_panel()
    left, right = st.columns([7, 5])
    with left, st.container(key="sr-panel-verdict", height="stretch"):
        st.html(ui.verdict_panel(P, K, as_of, colors))
    with right, st.container(key="sr-panel-timeline", height="stretch"):
        st.html(ui.timeline_panel(P, as_of, chart_end))

    with st.container(key="sr-panel-products"):
        st.html(ui.panel_head("Products", '<span class="sr-muted">Riskiest first</span>'))
        status_col, filter_col = st.columns([5, 4], vertical_alignment="bottom")
        status_col.html(ui.status_summary(P))
        with filter_col:
            counts = P["risk_tier"].value_counts()
            options = ["All", *[t for t in ui.TIERS if counts.get(t, 0)]]
            tier_filter = st.segmented_control(
                "Show", options, default="All", required=True, key="tier_filter", label_visibility="collapsed",
                format_func=lambda t: f"All {len(P)}" if t == "All" else f"{ui.TIER_LABEL[t]} {counts[t]}")
            pe_label = ui.md(pes[0]) if len(pes) == 1 else "period end"
            st.html(ui.meter_legend(buffer_weeks, pe_label))
        shown = P if tier_filter in (None, "All") else P[P["risk_tier"] == tier_filter]
        st.html(ui.product_cards(shown, as_of, buffer_weeks))

    chart_col, burn_col = st.columns([7, 5])
    with chart_col, st.container(key="sr-panel-chart", height="stretch"):
        st.html(ui.panel_head("Money left, by product", f'<span class="sr-muted">{ui.md(as_of)} to {ui.md(chart_end)}</span>'))
        chart_slot = st.empty()
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            st.html(ui.chart_legend(), width="content")
            show_slip = st.toggle("Show slip case", value=True, key="show_slip")
        traj = cached_trajectories(str(data_dir), str(output_dir), mtimes, snap_mtime, cfg_items, chart_end)
        chart_slot.plotly_chart(ui.runway_figure(traj, P, colors, as_of, chart_end, buffer_weeks, show_slip),
                                theme=None, config={"displayModeBar": False}, key="runway_chart")
    with burn_col, st.container(key="sr-panel-burn", height="stretch"):
        st.html(ui.burn_panel(P, K))

# --------------------------------------------------------------------------------------
# Products — detail and recommended actions (names shown here only, never in exports)
# --------------------------------------------------------------------------------------
with tab_products:
    names = result.member_burn.drop_duplicates("member_id").set_index("member_id")["name"]
    for _, p in P.iterrows():
        label = f"{TIER_MD[p['risk_tier']]} **{ui.short(p['product_id'])}** · {p['product_name']}"
        with st.expander(label, expanded=p["risk_tier"] in ("Critical", "Warning")):
            st.markdown(f"_{p['risk_reason']}_")
            a, b, c = st.columns(3)
            a.metric("Runs out (normal pace)", fe._fmt_date(p["base_depletion_date"]))
            b.metric("Runs out (if work slips)", fe._fmt_date(p["slip_depletion_date"]))
            c.metric("Backlog that fits", f"{fe._fmt_num(p['base_deliverable_points'], 0)} / "
                                          f"{fe._fmt_num(p['remaining_backlog_points'], 0)} pts")
            if fe.has_flag(p["false_velocity"]):
                st.markdown(f":orange[:material/warning:] **False Velocity:** {p['false_velocity']}")
            if p["context_switching"]:
                items = [f"{names.get(x['member_id'], x['member_id'])} ({x['role']}, {x['allocation_pct']:g}% here; "
                         f"also {', '.join(x['other_products']) or str(int(x['unallocated_pct'])) + '% unallocated'})"
                         for x in p["context_switching"]]
                st.markdown(":orange[:material/call_split:] **Context-Switching Risk:** " + "; ".join(items))
            if p["rolloff"]:
                items = [f"{names.get(r['member_id'], r['member_id'])} ({r['role']}) ends "
                         f"{r['contract_end_date']:%b %d}{' (inside the cliff buffer)' if r.get('in_buffer') else ''}, "
                         f"{r['share_of_burn_pct']:.0f}% of burn" for r in p["rolloff"]]
                st.markdown(":red[:material/person_remove:] **Contractor Roll-Off / Turnover Risk:** " + "; ".join(items))
            st.markdown("**Recommended actions**")
            st.markdown("\n".join(f"1. {act}" for act in p["actions"]))
            team = result.member_burn[result.member_burn["product_id"] == p["product_id"]][
                ["member_id", "name", "role", "cost_type", "allocation_pct", "blended_hourly_rate", "weekly_cost",
                 "sprint_cost", "contract_end_date"]]
            st.dataframe(team, hide_index=True, height=(len(team) + 1) * 35 + 3, column_config={
                "allocation_pct": st.column_config.NumberColumn("Alloc %", format="%.0f%%"),
                "blended_hourly_rate": st.column_config.NumberColumn("Rate", format="$%.0f/h"),
                "weekly_cost": st.column_config.NumberColumn("Weekly cost", format="$%,.0f"),
                "sprint_cost": st.column_config.NumberColumn("Sprint cost", format="$%,.0f"),
                "contract_end_date": st.column_config.DateColumn("Contract end"),
            })

    def _flags(p) -> str:
        out = []
        if fe.has_flag(p["false_velocity"]):
            out.append("False Velocity")
        if p["context_switching"]:
            out.append(f"Context-Switch ({len(p['context_switching'])})")
        if p["rolloff"]:
            out.append(f"Roll-Off ({len(p['rolloff'])})")
        return ", ".join(out) or "—"

    with st.container(key="sr-panel-table"):
        st.html(ui.panel_head("All numbers", '<span class="sr-muted">One row per product, normal pace unless noted</span>'))
        table = pd.DataFrame({
            "Product": P["product_id"] + " — " + P["product_name"],
            "Risk": P["risk_tier"].map(TIER_TABLE_LABEL),
            "Weekly burn": P["base_weekly_burn"],
            "Base depletion": P["base_depletion_date"],
            "Slip depletion": P["slip_depletion_date"],
            "Base variance (wks)": pd.to_numeric(P["base_variance_weeks"], errors="coerce"),
            "Gap @ period end": P["base_gap_at_period_end"],
            "Contractor share": P["contractor_share_pct"],
            "Carryover %": P["carryover_pct"],
            "Rework %": P["rework_pct"],
            "Net velocity": P["base_net_velocity"],
            "Unfunded pts": P["base_unfunded_points"],
            "Backlog pts": P["remaining_backlog_points"],
            "Flags": P.apply(_flags, axis=1),
        })
        st.dataframe(
            table, hide_index=True, height=(len(table) + 1) * 35 + 3,
            column_config={
                "Weekly burn": st.column_config.NumberColumn(format="$%,.0f"),
                "Gap @ period end": st.column_config.NumberColumn(format="$%,.0f", help="+ surplus / − shortfall (Base)"),
                "Base depletion": st.column_config.DateColumn(format="YYYY-MM-DD"),
                "Slip depletion": st.column_config.DateColumn(format="YYYY-MM-DD"),
                "Base variance (wks)": st.column_config.NumberColumn(format="%+.1f", help="Depletion vs period_end"),
                "Contractor share": st.column_config.ProgressColumn(format="%.0f%%", min_value=0, max_value=100),
                "Carryover %": st.column_config.NumberColumn(format="%.0f%%"),
                "Rework %": st.column_config.NumberColumn(format="%.0f%%"),
                "Net velocity": st.column_config.NumberColumn(format="%.1f", help="pts/sprint after drag (Base)"),
                "Unfunded pts": st.column_config.NumberColumn(format="%.0f"),
                "Backlog pts": st.column_config.NumberColumn(format="%.0f"),
            },
        )

# --------------------------------------------------------------------------------------
# Changes — what moved since the last export, data notes, assumptions
# --------------------------------------------------------------------------------------
with tab_changes:
    with st.container(key="sr-panel-changes"):
        st.html(ui.panel_head("What changed since the last export"))
        if DEMO_MODE:
            st.markdown("Not available in the demo: this section compares each export with the previous one, "
                        "and the demo doesn't save exports.")
        else:
            st.markdown("\n".join(f"- {line}" for line in result.delta_summary))
        st.markdown("**Key drivers**")
        st.markdown("\n".join(f"- {line}" for line in fe.key_drivers(P)))
    if result.freshness_warnings or result.issues:
        with st.container(key="sr-panel-issues"):
            st.html(ui.panel_head("Data notes", '<span class="sr-muted">Surfaced as found, never filled in</span>'))
            if result.freshness_warnings:
                st.markdown("**Data freshness:** the as-of date differs from the last sync, so remaining_budget "
                            "is not adjusted.\n\n" + "\n".join(f"- {w}" for w in result.freshness_warnings))
            if result.issues:
                st.markdown("\n".join(f"- {i}" for i in result.issues))
    with st.container(key="sr-panel-assumptions"):
        st.html(ui.panel_head("Model assumptions"))
        st.markdown("\n".join(f"- {a}" for a in cfg.assumptions()))
        st.caption(f"Client: {client_name}. Source: {bundle.source_label}. "
                   f"Inputs loaded {bundle.loaded_at_utc:%Y-%m-%d %H:%M:%S} UTC.")

# --------------------------------------------------------------------------------------
# Reports — exports (member_id only)
# --------------------------------------------------------------------------------------
with tab_reports, st.container(key="sr-panel-reports"):
    st.html(ui.panel_head("Reports"))
    if DEMO_MODE:
        st.caption("Exports use member IDs only, never names. In the demo, reports download to your "
                   "computer; nothing is saved on the server.")
    else:
        st.caption(f"Exports use member IDs only, never names. Write reports saves to {output_dir} and sets "
                   "the baseline for this client's next \"What changed\" summary.")
    with st.container(horizontal=True):
        if not DEMO_MODE and st.button("Write reports", type="primary", icon=":material/save:", key="write_reports_tab"):
            paths = fe.write_outputs(result, bundle, output_dir, summary_text)
            st.toast(f"Saved {paths['report'].name} and {paths['forecast'].name} to {output_dir}",
                     icon=":material/check_circle:")
        st.download_button("Download Markdown brief", fe.render_markdown_report(result, bundle, summary_text),
                           file_name=fe.REPORT_FILENAME, mime="text/markdown", icon=":material/description:")
        st.download_button("Download forecast CSV", fe.forecast_table(result).to_csv(index=False),
                           file_name=fe.FORECAST_FILENAME, mime="text/csv", icon=":material/table_view:")
