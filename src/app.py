"""Meskhenet AI — Streamlit dashboard.

Run:  streamlit run src/app.py

All math lives in forecast_engine; the look (CSS, HTML pieces, runway chart) lives in ui.
This file only handles controls, caching and layout.
Full names appear here (local only); exports use member_id.

Public demo (e.g. Streamlit Community Cloud): set SPRINTRUNWAY_DEMO=1 as an environment variable
or secret. The app is then locked to the bundled sample data, and controls that read or write the
server's filesystem are hidden.
"""

from __future__ import annotations

import importlib
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

# Streamlit Cloud can keep an old copy of a helper module after a deploy (the app then fails on a name
# the new code added). Reload, in dependency order, any helper loaded by an older run or whose file has
# changed since it was loaded. reload() updates the module in place, so other modules' references see it.
_HELPERS = ("forecast_engine", "ui", "ai_summary", "portal", "notify", "workbook")
_HERE = Path(__file__).resolve().parent
for _name in _HELPERS:
    _mod = sys.modules.get(_name)
    if _mod is not None and getattr(_mod, "_sr_mtime", None) != (_HERE / f"{_name}.py").stat().st_mtime:
        importlib.reload(_mod)

import ai_summary as ai
import forecast_engine as fe
import notify
import portal as pt
import ui
import workbook

for _name in _HELPERS:
    sys.modules[_name]._sr_mtime = (_HERE / f"{_name}.py").stat().st_mtime

_ICON = ui.ASSETS / "meskhenet-icon.png"
st.set_page_config(page_title="Meskhenet AI", page_icon=str(_ICON) if _ICON.exists() else "📉", layout="wide",
                   initial_sidebar_state="collapsed")

# Light / dark. Streamlit would follow the viewer's system setting; the brand opens in light mode, and the
# header switch picks dark. The choice lives in this browser's localStorage ("meskhenet-theme"); the script
# writes it into Streamlit's own theme setting and reloads the page only when the two differ.
THEME = ui.use_theme(st.context.theme.type)
_want = st.session_state.pop("_theme_want", None)
with st.container(key="sr-theme-js"):
    components.html(f"""<script>
(() => {{
  const win = window.parent, ls = win.localStorage, mine = "meskhenet-theme";
  const key = "stActiveTheme-" + win.location.pathname + "-v2";
  const want = {('"' + _want + '"') if _want in ("Light", "Dark") else "null"};
  if (want) ls.setItem(mine, want);
  const pick = ls.getItem(mine) || "Light";
  const stored = JSON.parse(ls.getItem(key) || "null");
  const system = win.matchMedia("(prefers-color-scheme: dark)").matches ? "Dark" : "Light";
  const showing = stored === "Light" || stored === "Dark" ? stored : system;
  if (stored === pick) return;
  ls.setItem(key, JSON.stringify(pick));
  if (showing !== pick) win.location.reload();
}})();
</script>""", height=0)
st.html(ui.css())


def theme_switch() -> None:
    """Header button that flips light / dark (the page reloads in the new theme)."""
    dark = THEME == "dark"
    if st.button("", icon=":material/light_mode:" if dark else ":material/dark_mode:", type="tertiary", key="theme_switch",
                 help="Switch to light mode" if dark else "Switch to dark mode"):
        st.session_state["_theme_want"] = "Light" if dark else "Dark"
        st.rerun()

PRIVACY_LINK = "[Privacy policy](?page=privacy)"


def _support_email() -> str:
    """Contact address for the privacy page: SPRINTRUNWAY_SUPPORT_EMAIL if set, else the public business address."""
    return pt.normalize_email(os.environ.get("SPRINTRUNWAY_SUPPORT_EMAIL", "")) or ui.CONTACT_EMAIL


if st.query_params.get("page") == "privacy":
    contact = _support_email()
    st.markdown(ui.privacy_policy(f"**{contact}**" if contact else "the support email on the Google sign-in screen"))
    st.markdown("[← Back to Meskhenet AI](?)")
    st.stop()

DEFAULT_AS_OF = date(2026, 11, 21)
SCHEDULE_TABLE_LABEL = {"Late": "🔴 Late", "At risk": "🟠 At risk", "On track": "🟢 On track",
                        "Can't estimate": "⚪ Can't estimate", "No due date": "— No due date"}
SCHEDULE_MD = {"Late": ":red[:material/event_busy:]", "At risk": ":orange[:material/schedule:]",
               "On track": ":green[:material/event_available:]", "Can't estimate": ":violet[:material/help:]",
               "No due date": ""}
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
# Who is looking? Public demo, you on your Mac, a signed-in client, or you as admin.
# --------------------------------------------------------------------------------------
def _auth_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:  # no secrets file
        return False


AUTH_READY = _auth_configured()
DEV_USER = pt.normalize_email(os.environ.get("SPRINTRUNWAY_DEV_USER", ""))   # local testing only; never a secret
PORTAL_ON = AUTH_READY or bool(DEV_USER)
MANAGE_CHOICE = "Manage clients"
TEMPLATE_PATH = fe.PROJECT_ROOT / "templates" / "meskhenet_inputs.xlsx"


def _signed_in_email() -> str:
    if DEV_USER:
        return DEV_USER
    if AUTH_READY and st.user.is_logged_in:
        return pt.normalize_email(st.user.get("email", ""))
    return ""


try:
    if DEV_USER:    # local testing never touches the live bucket, even when .env holds the Supabase keys
        store = pt.LocalStore(os.environ.get("SPRINTRUNWAY_PORTAL_DIR", pt.DEFAULT_PORTAL_DIR))
    else:
        store = pt.make_store() if PORTAL_ON else None
except pt.PortalError as exc:
    st.error(str(exc))
    st.stop()
EMAIL = _signed_in_email() if PORTAL_ON else ""
IS_ADMIN = bool(EMAIL) and EMAIL in pt.admin_emails()
PORTAL_CLIENT = pt.client_for(store, EMAIL) if EMAIL and not IS_ADMIN else None
if EMAIL and not IS_ADMIN and PORTAL_CLIENT is None and pt.trials_enabled():
    try:
        PORTAL_CLIENT = pt.start_trial(store, EMAIL)      # their own private page, capped uploads
        notify.trial_started(EMAIL)                        # first sign-in only: next time client_for finds it
    except pt.PortalError as exc:
        st.error(str(exc))
        st.stop()
if EMAIL and not IS_ADMIN and PORTAL_CLIENT is None:
    with st.container(key="sr-panel-unknown"):
        st.html(ui.panel_head("Almost there"))
        st.markdown(f"You're signed in as **{EMAIL}**, but this email isn't set up for a Meskhenet AI page yet. "
                    "Reply to the email you got from us, or ask your contact to add this address.")
        if AUTH_READY:
            st.button("Sign out", on_click=st.logout, key="signout_unknown")
    st.stop()

def _client_label(c: pt.Client) -> str:
    return f"{c.name} (trial)" if c.trial else c.name


# --------------------------------------------------------------------------------------
# Top bar — brand, client, scenario, upload / Write reports, sign-in
# --------------------------------------------------------------------------------------
write_clicked = False
view_client: pt.Client | None = PORTAL_CLIENT     # the portal client whose page is showing
with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="sr-topbar"):
    st.html(ui.brand(), width="content")
    if PORTAL_CLIENT:
        chip = "Free trial" if PORTAL_CLIENT.trial else PORTAL_CLIENT.name
        st.html(f'<span class="sr-chip" style="background: {ui.ACCENT_SOFT}">{ui.escape(chip)}</span>', width="content")
        choice = PORTAL_CLIENT.name
    elif DEMO_MODE and not IS_ADMIN:
        st.html(f'<span class="sr-chip" style="background: {ui.ACCENT_SOFT}">Demo with sample data</span>', width="content")
        choice = SAMPLE_CHOICE
    else:
        portal_names = {_client_label(c): c for c in store.clients()} if IS_ADMIN else {}
        local = [] if DEMO_MODE else [*_client_folders(), CUSTOM_CHOICE]
        options = [SAMPLE_CHOICE, *([MANAGE_CHOICE] if IS_ADMIN else []), *portal_names, *local]
        choice = st.selectbox("Client", options, key="client", label_visibility="collapsed", width=240,
                              help=f"Each folder in {CLIENTS_DIR} is one client, holding one .xlsx workbook "
                                   "or the three CSVs." + (" Portal clients upload their own." if IS_ADMIN else ""))
        view_client = portal_names.get(choice)
    # Scenario controls apply to every tab.
    with st.popover("Scenario", icon=":material/tune:", key="scenario"):
        as_of = st.date_input("As-of date", value=date.today() if view_client else DEFAULT_AS_OF, key="as_of")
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
    if view_client is not None:
        with st.popover("Upload spreadsheet", icon=":material/upload:", key="upload_pop"):
            upload_box = st.container()
    if not DEMO_MODE and view_client is None and choice != MANAGE_CHOICE:
        write_clicked = st.button("Write reports", type="primary", key="write_reports",
                                  help="Save the Markdown brief and forecast CSV for this client. "
                                       "Exports use member IDs only, never names.")
    if AUTH_READY and not DEV_USER:
        if EMAIL:
            st.button("Sign out", type="tertiary", on_click=st.logout, key="signout")
        else:
            st.button("Client sign-in", type="tertiary", icon=":material/login:", on_click=st.login, key="signin")
    theme_switch()

CAN_WRITE = not DEMO_MODE and view_client is None     # local files only; portal briefs are written at upload


@st.cache_data(show_spinner=False)
def _example_bytes(day: date) -> bytes:
    """The filled-in example, dated relative to today so it always shows Critical, Warning and Healthy."""
    return workbook.example_workbook(day)


def template_buttons(key: str) -> None:
    with st.container(horizontal=True, gap="small"):
        st.download_button("Blank template", TEMPLATE_PATH.read_bytes(), file_name=TEMPLATE_PATH.name,
                           icon=":material/download:", key=f"tmpl_{key}",
                           help="Has an Example tab showing a filled-in workbook.")
        st.download_button("Filled-in example", _example_bytes(date.today()),
                           file_name=workbook.EXAMPLE_FILENAME, icon=":material/description:", key=f"ex_{key}",
                           help="A made-up company you can upload as-is to see a full dashboard.")


def upload_panel(client: pt.Client, first_time: bool) -> None:
    """Template download + upload. A good file is kept, forecast, briefed and summarized; a bad one is not kept."""
    left = pt.trial_uploads_left(client)
    if first_time:
        who = "" if client.trial else f", {client.name}"
        st.markdown(f"**Welcome{who}.** Fill in the template, upload it here, and your leadership "
                    "view and brief appear in about a minute.")
    if left is not None:
        st.caption(f"Free trial: {left} of {pt.TRIAL_MAX_UPLOADS} uploads left. Uploading the filled-in example "
                   "is free. Only you can see this page.")
        if left == 0:
            st.info("You've used all your trial uploads. Reply to us to keep going with a full Meskhenet AI page.",
                    icon=":material/hourglass_empty:")
            return
    template_buttons(f"up_{first_time}")
    f = st.file_uploader("Upload your filled-in template (.xlsx)", type=["xlsx"], key=f"up_{first_time}")
    st.caption("Your file is stored privately for your company only, so we can show what changed next time. "
               "Claude writes the summary from your computed results (product names, amounts, dates, member IDs), "
               "never people's names. You can delete your data at any time on the Reports tab. " + PRIVACY_LINK)
    if f is None or st.session_state.get("processed_upload") == f.file_id:
        return
    with st.spinner("Reading your spreadsheet and writing your brief…"):
        try:
            up = pt.process_upload(store, client, f.name, f.getvalue(), EMAIL or "admin",
                                   fe.ForecastConfig(as_of_date=date.today()))
        except pt.PortalError as exc:
            st.error(str(exc), icon=":material/error:")
            if not IS_ADMIN and st.session_state.get("failed_upload") != f.file_id:
                st.session_state["failed_upload"] = f.file_id   # one alert per file, not per rerun
                notify.upload_failed(client, EMAIL, f.name, str(exc))
            return
    if not IS_ADMIN:
        notify.upload_done(client, up)
    st.session_state["processed_upload"] = f.file_id
    st.session_state["upload_done"] = up.filename
    st.rerun()


def manage_clients() -> None:
    """Admin page: add, edit and remove portal clients; see uploads."""
    with st.container(key="sr-panel-manage"):
        st.html(ui.panel_head("Clients", '<span class="sr-muted">Each email sees only its own company</span>'))
        rows = []
        for c in store.clients():
            ups = store.uploads(c.client_id)
            last = ups[-1] if ups else None
            left = pt.trial_uploads_left(c)
            rows.append({"Client": c.name, "Type": "Trial" if c.trial else "Client",
                         "Trial uploads left": "" if left is None else left,
                         "Emails": ", ".join(c.emails), "Uploads": len(ups),
                         "Last upload (UTC)": last.uploaded_at_utc if last else "",
                         "By": last.uploaded_by if last else "", "Summary": last.summary_status if last else ""})
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True)
        else:
            st.caption("No clients yet. Add the first one below.")
        template_buttons("admin")
    with st.container(key="sr-panel-addclient"):
        st.html(ui.panel_head("Add or update a client"))
        with st.form("add_client", clear_on_submit=True):
            name = st.text_input("Company name")
            emails = st.text_area("Emails allowed to sign in (comma or line separated)")
            if st.form_submit_button("Save client", type="primary"):
                try:
                    cid = pt.slug(name)
                    existing = next((c for c in store.clients() if not c.trial and
                                     (c.client_id == cid or c.name.lower() == name.strip().lower())), None)
                    store.save_client(pt.Client(client_id=existing.client_id if existing else cid, name=name.strip(),
                                                emails=pt.parse_emails(emails),
                                                created_at_utc=existing.created_at_utc if existing else ""))
                    st.success(f"Saved {name.strip()}. They can now sign in with those emails.")
                except pt.PortalError as exc:
                    st.error(str(exc))
    trials = [c for c in store.clients() if c.trial]
    if trials:
        with st.container(key="sr-panel-convert"):
            st.html(ui.panel_head("Convert a trial", '<span class="sr-muted">Keeps their uploads and history</span>'))
            with st.form("convert_trial"):
                pick = st.selectbox("Trial", [c.name for c in trials])
                company = st.text_input("Company name")
                more = st.text_area("Teammates' emails to add (optional)")
                if st.form_submit_button("Make full client", type="primary"):
                    try:
                        c = next(c for c in trials if c.name == pick)
                        pt.convert_trial(store, c.client_id, company, pt.parse_emails(more))
                        st.success(f"{company.strip()} is now a full client with no upload limit.")
                    except pt.PortalError as exc:
                        st.error(str(exc))
    if store.clients():
        with st.container(key="sr-panel-removeclient"):
            st.html(ui.panel_head("Remove a client"))
            labels = {_client_label(c): c for c in store.clients()}
            pick = st.selectbox("Client to remove", list(labels), key="rm_pick")
            wipe = st.checkbox("Also delete all their uploaded files and briefs (can't be undone)", key="rm_wipe")
            if st.button("Remove client", key="rm_go"):
                c = labels[pick]
                store.remove_client(c.client_id)
                if wipe:
                    store.delete_client_data(c.client_id)
                st.success(f"Removed {pick}" + (" and deleted their data." if wipe else "; their files are kept."))
                st.rerun()


if choice == MANAGE_CHOICE:
    manage_clients()
    st.stop()

upload_record: pt.Upload | None = None
if view_client is not None:
    with upload_box:
        upload_panel(view_client, first_time=False)
    upload_record = pt.latest_upload(store, view_client.client_id)
    if st.session_state.pop("upload_done", None):
        st.toast("Your brief is ready.", icon=":material/check_circle:")
    if upload_record is None:
        with st.container(key="sr-panel-welcome"):
            st.html(ui.panel_head("Get your brief"))
            upload_panel(view_client, first_time=True)
        st.html(ui.footer())
        st.stop()
    data_dir, client_name = store.local_file(view_client.client_id, upload_record), view_client.name
    output_dir = store.output_dir(view_client.client_id)
elif DEMO_MODE or choice == SAMPLE_CHOICE:
    data_dir, client_name = fe.DEFAULT_DATA_DIR, SAMPLE_CHOICE
elif choice == CUSTOM_CHOICE:
    data_dir = Path(st.text_input("Folder or .xlsx file", str(fe.DEFAULT_DATA_DIR), key="custom_dir")).expanduser()
    client_name = data_dir.stem if data_dir.suffix.lower() == ".xlsx" else data_dir.name
    if _inside_repo(data_dir) and data_dir.resolve() != fe.DEFAULT_DATA_DIR.resolve():
        st.warning("This location is inside the project repo. Anything saved here can be committed "
                   "and pushed to the public GitHub repo.")
else:
    data_dir, client_name = CLIENTS_DIR / choice, choice
if not DEMO_MODE and view_client is None and _inside_repo(CLIENTS_DIR):
    st.warning(f"The clients folder ({CLIENTS_DIR}) is inside the project repo, so it's ignored. "
               "Move it outside the repo so client data can't be committed or pushed.")
if view_client is None:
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
    st.html(ui.footer())
    st.stop()
P, K = result.products, result.kpis

synced = [t for t in P["last_synced_utc"] if t is not None and not pd.isna(t)]
strip_slot.html(ui.info_strip(as_of, P, max(synced) if synced else None))

if DEMO_MODE and view_client is None:
    email = f"[{ui.CONTACT_EMAIL}](mailto:{ui.CONTACT_EMAIL})"
    ask = (f"Start a free trial with **Client sign-in**, or email {email}." if AUTH_READY else f"Email {email}.")
    st.info(f"**This is a demo with a fictional company.** Want this for your own teams? {ask}",
            icon=":material/science:")
if fe.is_example_data(bundle.budgets):          # the bundled demo uses PROD- IDs, so never here
    st.warning("**This looks like the Meskhenet AI example data, not your company's numbers.** "
               "Download the blank template and enter your own products to see your real forecast.",
               icon=":material/info:")
if result.freshness_warnings or result.issues:
    n_notes = len(result.freshness_warnings) + len(result.issues)
    st.warning(f"**Data needs attention:** {n_notes} note{'s' if n_notes != 1 else ''} about the inputs. "
               "See the Changes tab.", icon=":material/warning:")

# Claude-written summary: only ever requested when someone clicks the button; saved per client and scenario.
summary_hash = ai.facts_hash(ai.build_facts(result))
summary_path = ai.DEMO_SUMMARY_PATH if DEMO_MODE and view_client is None else output_dir / ai.SUMMARY_FILENAME
summary = st.session_state.get(f"ai_summary_{summary_hash}") or ai.load_summary(summary_path, summary_hash)
summary_text = summary.text if summary else None

if write_clicked:
    paths = fe.write_outputs(result, bundle, output_dir, summary_text)
    st.toast(f"Saved {paths['report'].name} and {paths['forecast'].name} to {output_dir}", icon=":material/check_circle:")

colors = ui.product_colors(P)
pes = ui.period_ends(P)
latest_pe = pes[-1] if pes else as_of + timedelta(days=60)
chart_end = latest_pe + timedelta(weeks=max(buffer_weeks, 1))

tab_lead, tab_overview, tab_products, tab_changes, tab_reports = st.tabs(
    ["Leadership", "Details", "Products", "Changes", "Reports"])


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
            if CAN_WRITE and st.button("Rewrite", type="tertiary", icon=":material/refresh:", key="ai_rewrite"):
                _write_summary()
        elif view_client is not None:
            st.caption("Your summary is written once per upload for the default scenario. Reset the Scenario "
                       "controls to see it, or upload again for a fresh one.")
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
# --------------------------------------------------------------------------------------
# --------------------------------------------------------------------------------------
# Leadership — the plain-English readout: headline, decisions, one row per product
# --------------------------------------------------------------------------------------
with tab_lead:
    with st.container(key="sr-panel-lead"):
        st.html(ui.leadership_top(P, K, as_of))
    with st.container(key="sr-panel-decisions"):
        st.html(ui.decisions_panel(P, as_of))
    with st.container(key="sr-panel-rows"):
        st.html(ui.product_rows(P))
    summary_panel()

# --------------------------------------------------------------------------------------
# Details — charts and cards for delivery leads
# --------------------------------------------------------------------------------------
with tab_overview:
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
            if p["target_release_date"] is not None:
                kind = f" ({p['deadline_type'].lower()} deadline)" if p["deadline_type"] else ""
                d, e, f_ = st.columns(3)
                d.metric(f"Due{kind}", fe._fmt_date(p["target_release_date"]))
                e.metric("Finishes (normal pace)", fe._fmt_date(p["base_completion_date"]))
                f_.metric("Finishes (if work slips)", fe._fmt_date(p["slip_completion_date"]))
                st.markdown(f"{SCHEDULE_MD[p['schedule_status']]} **Schedule: {p['schedule_status']}.** "
                            f"{p['schedule_reason']}")
                if p["money_runs_out_before_finish"]:
                    st.markdown(":red[:material/savings:] **Money runs out before the work finishes** "
                                f"({fe._fmt_date(p['base_depletion_date'])} vs. "
                                f"{fe._fmt_date(p['base_completion_date'])}).")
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
        if P["target_release_date"].notna().any():          # only when the file has due dates
            table.insert(2, "Due", P["target_release_date"].map(lambda d: d.isoformat() if d else "—")
                         + P["deadline_type"].map(lambda k: f" ({k})" if k else ""))
            table.insert(3, "Schedule", P["schedule_status"].map(SCHEDULE_TABLE_LABEL))
            table.insert(4, "Finishes (Base)", P["base_completion_date"])
        st.dataframe(
            table, hide_index=True, height=(len(table) + 1) * 35 + 3,
            column_config={
                "Weekly burn": st.column_config.NumberColumn(format="$%,.0f"),
                "Gap @ period end": st.column_config.NumberColumn(format="$%,.0f", help="+ surplus / − shortfall (Base)"),
                "Base depletion": st.column_config.DateColumn(format="YYYY-MM-DD"),
                "Finishes (Base)": st.column_config.DateColumn(format="YYYY-MM-DD",
                                                               help="When the backlog is done at today's net velocity"),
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
        st.html(ui.panel_head("What changed since the last upload" if view_client else
                              "What changed since the last export"))
        if view_client is not None:
            st.markdown("\n".join(f"- {line}" for line in upload_record.changes))
        elif DEMO_MODE:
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
    if view_client is not None:
        st.caption(f"Your brief from the upload of {upload_record.uploaded_at_utc[:10]}. Exports use member IDs "
                   "only, never names.")
    elif DEMO_MODE:
        st.caption("Exports use member IDs only, never names. In the demo, reports download to your "
                   "computer; nothing is saved on the server.")
    else:
        st.caption(f"Exports use member IDs only, never names. Write reports saves to {output_dir} and sets "
                   "the baseline for this client's next \"What changed\" summary.")
    with st.container(horizontal=True):
        if CAN_WRITE and st.button("Write reports", type="primary", icon=":material/save:", key="write_reports_tab"):
            paths = fe.write_outputs(result, bundle, output_dir, summary_text)
            st.toast(f"Saved {paths['report'].name} and {paths['forecast'].name} to {output_dir}",
                     icon=":material/check_circle:")
        st.download_button("Download Markdown brief", fe.render_markdown_report(result, bundle, summary_text),
                           file_name=fe.REPORT_FILENAME, mime="text/markdown", icon=":material/description:")
        st.download_button("Download forecast CSV", fe.forecast_table(result).to_csv(index=False),
                           file_name=fe.FORECAST_FILENAME, mime="text/csv", icon=":material/table_view:")
    if view_client is not None and (PORTAL_CLIENT is not None or IS_ADMIN):
        with st.expander("Delete " + ("my company's" if PORTAL_CLIENT else "this client's") + " data"):
            st.caption("Deletes every uploaded spreadsheet, brief and summary for this company. It can't be undone. "
                       "Sign-in access stays until we remove it. " + PRIVACY_LINK)
            if st.checkbox("Yes, delete everything", key="del_confirm") and st.button("Delete now", key="del_go"):
                store.delete_client_data(view_client.client_id)
                st.session_state.pop("processed_upload", None)
                st.rerun()

st.html(ui.footer())
