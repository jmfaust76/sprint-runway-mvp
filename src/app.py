"""Meskhenet AI: Streamlit dashboard.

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
  if (stored !== pick) {{
    ls.setItem(key, JSON.stringify(pick));
    if (showing !== pick) {{ win.location.reload(); return; }}
  }}
  // In-page links: "#product-0" opens that product on the Products view, "#try" scrolls to the call to action.
  const doc = win.document;
  if (win.__mkLinks) doc.removeEventListener("click", win.__mkLinks, true);
  win.__mkLinks = (e) => {{
    const a = e.target.closest && e.target.closest('a[href^="#product-"], a[href="#try"]');
    if (!a) return;
    e.preventDefault();
    const id = a.getAttribute("href").slice(1);
    if (id === "try") {{
      const box = doc.querySelector(".st-key-sr-cta");
      if (box) box.scrollIntoView({{ behavior: "smooth", block: "center" }});
      return;
    }}
    const nav = [...doc.querySelectorAll(".st-key-nav button")].find((b) => b.textContent.trim() === "Products");
    if (nav) nav.click();
    let tries = 0;
    const open = () => {{
      const box = doc.querySelector(".st-key-" + id), d = box && box.querySelector("details");
      if (!d) {{ if (tries++ < 40) win.setTimeout(open, 100); return; }}
      if (!d.open) d.querySelector("summary").click();
      win.setTimeout(() => box.scrollIntoView({{ behavior: "smooth", block: "start" }}), 150);
    }};
    open();
  }};
  doc.addEventListener("click", win.__mkLinks, true);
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

DEFAULT_AS_OF = date(2026, 12, 24)
SCHEDULE_MD = {"Late": ":red[:material/event_busy:]", "At risk": ":orange[:material/schedule:]",
               "On track": ":green[:material/event_available:]", "Can't estimate": ":violet[:material/help:]",
               "No due date": ""}
VIEWS = ("Dashboard", "Products", "How it works")
SAMPLE_NAME = "Sample Business (example data)"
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
def cached_file_as_of(location: str, mtime: float) -> date | None:
    return fe.file_as_of(location)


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
# Top bar: brand, client, views, upload / Write reports, sign-in
# --------------------------------------------------------------------------------------
def _sign_in() -> None:
    """Google sign-in, which opens (or starts) the visitor's own private page."""
    if AUTH_READY:
        st.login()
    else:
        st.session_state["_no_auth"] = True


if st.query_params.get("page") == "signin" and not EMAIL:        # where the home page's "Start free trial" lands
    with st.container(horizontal=True, vertical_alignment="center", key="sr-topbar"):
        st.html(ui.brand(), width="content")
    with st.container(key="sr-panel-signin"):
        st.html(ui.panel_head("Sign in or start your free trial"))
        st.markdown("Sign in with Google to open your own private page. Then download the template, fill it in and "
                    "upload it to see your forecast.\n\nAlready a client? Use the same button.")
        with st.container(horizontal=True, vertical_alignment="center"):
            st.button("Continue with Google", type="primary", on_click=_sign_in, key="signin_page")
            st.markdown("[See the sample forecast first](?)")
        st.caption(PRIVACY_LINK)
    if st.session_state.pop("_no_auth", False):
        st.toast("Sign-in isn't set up on this computer. It works on the hosted site.", icon=":material/info:")
    st.stop()

if st.session_state.pop("_no_auth", False):
    st.toast("Sign-in isn't set up on this computer. It works on the hosted site.", icon=":material/info:")

write_clicked = False
view_client: pt.Client | None = PORTAL_CLIENT     # the portal client whose page is showing
with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="sr-topbar"):
    st.html(ui.brand(), width="content")
    if PORTAL_CLIENT:
        chip = "Free trial" if PORTAL_CLIENT.trial else PORTAL_CLIENT.name
        st.html(f'<span class="sr-chip" style="background: {ui.ACCENT_SOFT}">{ui.escape(chip)}</span>', width="content")
        choice = PORTAL_CLIENT.name
    elif DEMO_MODE and not IS_ADMIN:
        choice = SAMPLE_CHOICE
    else:
        portal_names = {_client_label(c): c for c in store.clients()} if IS_ADMIN else {}
        local = [] if DEMO_MODE else [*_client_folders(), CUSTOM_CHOICE]
        options = [SAMPLE_CHOICE, *([MANAGE_CHOICE] if IS_ADMIN else []), *portal_names, *local]
        choice = st.selectbox("Client", options, key="client", label_visibility="collapsed", width=240,
                              help=f"Each folder in {CLIENTS_DIR} is one client, holding one .xlsx workbook "
                                   "or the three CSVs." + (" Portal clients upload their own." if IS_ADMIN else ""))
        view_client = portal_names.get(choice)
    view = st.segmented_control("View", VIEWS, default=VIEWS[0], required=True, key="nav", label_visibility="collapsed")
    if view_client is not None:
        with st.popover("Upload spreadsheet", icon=":material/upload:", key="upload_pop"):
            upload_box = st.container()
    if not DEMO_MODE and view_client is None and choice != MANAGE_CHOICE:
        write_clicked = st.button("Write reports", type="primary", key="write_reports",
                                  help="Save the Markdown brief and forecast CSV for this client. "
                                       "Exports use member IDs only, never names.")
    PUBLIC = DEMO_MODE and view_client is None and not EMAIL       # a visitor on the public demo
    if PUBLIC:
        st.button("Sign in", type="tertiary", on_click=_sign_in, key="signin")
        st.html('<a class="sr-try" href="#try">Try it with your numbers</a>', width="content")
    elif AUTH_READY and not DEV_USER:
        if EMAIL:
            st.button("Sign out", type="tertiary", on_click=st.logout, key="signout")
        else:
            st.button("Sign in", type="tertiary", icon=":material/login:", on_click=_sign_in, key="signin")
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
                           help="Four short tabs: Settings, Products, Team and Sprints.")
        st.download_button("Filled-in example", _example_bytes(date.today()),
                           file_name=workbook.EXAMPLE_FILENAME, icon=":material/description:", key=f"ex_{key}",
                           help="A made-up company you can upload as-is to see a full dashboard.")


def upload_panel(client: pt.Client, first_time: bool) -> None:
    """Template download + upload. A good file is kept, forecast, briefed and summarized; a bad one is not kept."""
    left = pt.trial_uploads_left(client)
    if first_time:
        who = "" if client.trial else f", {client.name}"
        st.markdown(f"**Welcome{who}.** Fill in the template, upload it here, and your dashboard "
                    "and brief appear in about a minute.")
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
               "never people's names. You can delete your data at any time under How it works. " + PRIVACY_LINK)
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
# Status line (filled in once the forecast has loaded) and what-if settings
# --------------------------------------------------------------------------------------
status_slot = st.empty()
WHO = SAMPLE_NAME if Path(data_dir) == fe.DEFAULT_DATA_DIR else client_name

# The controls live on "How it works"; every view reads their current values here. They keep their values
# for the whole session (persist_state), and these are the defaults until someone changes one.
AS_OF_KEY = f"as_of_{ui.escape(client_name)}"
default_as_of = date.today() if view_client else DEFAULT_AS_OF
if Path(data_dir) != fe.DEFAULT_DATA_DIR:                 # the template says which day its numbers are from
    default_as_of = cached_file_as_of(str(data_dir), _mtime(Path(data_dir))) or default_as_of
DEFAULTS = {AS_OF_KEY: default_as_of, "buffer_weeks": 2, "slip_mult": 1.20, "slip_drag": 20, "opt_uplift": 10,
            "opt_drag": 50, "honor": False}
SET = {k: st.session_state.get(k, v) for k, v in DEFAULTS.items()}
as_of = SET[AS_OF_KEY] or default_as_of
buffer_weeks = SET["buffer_weeks"]
settings_changed = any(SET[k] != v for k, v in DEFAULTS.items())

cfg = fe.ForecastConfig(as_of_date=as_of, cliff_buffer_weeks=float(buffer_weeks), slip_cost_multiplier=SET["slip_mult"],
                        slip_drag_increase=SET["slip_drag"] / 100, optimistic_velocity_uplift=SET["opt_uplift"] / 100,
                        optimistic_drag_reduction=SET["opt_drag"] / 100, honor_contract_end_dates=SET["honor"])
cfg_items = tuple(sorted(fe.asdict(cfg).items()))

try:
    src = fe.resolve_source(data_dir)
    mtimes = src.file_mtimes()
    snap_mtime = _mtime(output_dir / fe.SNAPSHOT_FILENAME)
    bundle, result = cached_forecast(str(data_dir), str(output_dir), mtimes, snap_mtime, cfg_items)
except (fe.InputSourceError, FileNotFoundError) as exc:
    status_slot.html(ui.status_line(WHO, as_of, None))
    st.error(f"**Can't load {client_name}:** {exc}")
    st.html(ui.footer())
    st.stop()
P, K = result.products, result.kpis

synced = [t for t in P["last_synced_utc"] if t is not None and not pd.isna(t)]
status_slot.html(ui.status_line(WHO, as_of, P))
if settings_changed:
    st.info("**What-if settings are on.** These numbers use your changes, not the defaults. Change or reset them under "
            "How it works.", icon=":material/tune:")
if fe.is_example_data(bundle.budgets):          # the bundled sample uses PROD- IDs, so never here
    st.warning("**This looks like the Meskhenet AI example data, not your company's numbers.** "
               "Fill in the blank template with your own products and company name to see your real forecast.",
               icon=":material/info:")
if result.freshness_warnings or result.issues:
    n_notes = len(result.freshness_warnings) + len(result.issues)
    st.warning(f"**Data needs attention:** {n_notes} note{'s' if n_notes != 1 else ''} about the inputs. "
               "See How it works.", icon=":material/warning:")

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
chart_end = latest_pe + timedelta(weeks=buffer_weeks + 1)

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
            st.caption("Your summary is written once per upload for the default settings. Reset the what-if "
                       "settings to see it, or upload again for a fresh one.")
        elif not ai.api_key_available():
            st.caption("Claude can write a short plain-English summary of this forecast for your exec readout. "
                       "To turn it on, add ANTHROPIC_API_KEY to a .env file in the project folder, then restart "
                       "the dashboard.")
        else:
            st.caption("Sends this forecast's results to Anthropic's API: product names, dollar amounts, dates and "
                       "member IDs, never personal names. Each summary uses a few cents of your API credits.")
            if st.button("Write summary with Claude", icon=":material/auto_awesome:", key="ai_write"):
                _write_summary()


def write_reports() -> None:
    paths = fe.write_outputs(result, bundle, output_dir, summary_text)
    st.toast(f"Saved {paths['report'].name} and {paths['forecast'].name} to {output_dir}", icon=":material/check_circle:")


def call_to_action() -> None:
    """Public demo only: get the template, or sign in to start a free trial."""
    with st.container(horizontal=True, vertical_alignment="center", gap="medium", key="sr-cta"):
        st.html(ui.cta(), width="stretch")
        with st.container(horizontal=True, gap="small", width="content"):
            st.download_button("Download the template", TEMPLATE_PATH.read_bytes(), file_name=TEMPLATE_PATH.name, key="tmpl_cta")
            st.button("Start free trial", on_click=_sign_in, key="trial_cta")


# --------------------------------------------------------------------------------------
# Dashboard: the headline, money, decisions, finish dates and one row per product
# --------------------------------------------------------------------------------------
def dashboard_view() -> None:
    st.html(ui.hero(P, K, as_of) + ui.kpi_cards(P, K))
    chart_col, decisions_col = st.columns([17, 9], gap="small")
    with chart_col, st.container(key="sr-panel-chart", height="stretch"):
        st.html(ui.chart_head())
        traj = cached_trajectories(str(data_dir), str(output_dir), mtimes, snap_mtime, cfg_items, chart_end)
        st.plotly_chart(ui.runway_figure(traj, P, colors, as_of, chart_end, buffer_weeks), theme=None,
                        config={"displayModeBar": False}, key="runway_chart")
    with decisions_col, st.container(key="sr-panel-decisions", height="stretch"):
        st.html(ui.decisions_card(P, as_of))
    with st.container(key="sr-panel-finish"):
        st.html(ui.finish_timeline(P, as_of, colors))
    st.html(ui.products_table(P, K))
    if not PUBLIC:
        summary_panel()


# --------------------------------------------------------------------------------------
# Products: one section per product (names shown here only, never in exports)
# --------------------------------------------------------------------------------------
def product_section(i: int, p, names) -> None:
    status = ui.TIER_LABEL[p["risk_tier"]]
    label = f"{TIER_MD[p['risk_tier']]} **{p['display_name']}** · {status}"
    if p["target_release_date"] is not None:
        label += f" · {p['schedule_status']}"
    with st.container(key=f"product-{i}"), st.expander(label, expanded=p["risk_tier"] in ("Critical", "Warning")):
        st.markdown(p["risk_reason"])
        st.html(ui.product_facts(p))
        if p["target_release_date"] is not None:
            st.markdown(f"{SCHEDULE_MD[p['schedule_status']]} **Schedule: {p['schedule_status']}.** {p['schedule_reason']}")
            if p["money_runs_out_before_finish"]:
                st.markdown(":red[:material/savings:] **Money runs out before the work is done:** "
                            f"{ui.md(p['base_depletion_date'])}, and the work finishes {ui.md(p['base_completion_date'])}.")
        if fe.has_flag(p["false_velocity"]):
            st.markdown(f":orange[:material/warning:] **Velocity is higher than what actually ships:** {p['false_velocity']}.")
        if p["context_switching"]:
            items = [f"{names.get(x['member_id'], x['member_id'])} ({x['role']}, {x['allocation_pct']:g}% here, "
                     f"also {', '.join(x['other_products']) or str(int(x['unallocated_pct'])) + '% not assigned'})"
                     for x in p["context_switching"]]
            st.markdown(":orange[:material/call_split:] **People split across products:** " + "; ".join(items))
        if p["rolloff"]:
            items = [f"{names.get(r['member_id'], r['member_id'])} ({r['member_id']}, {r['role']}) on "
                     f"{ui.md(r['contract_end_date'])}{', in the grace period' if r.get('in_buffer') else ''}, "
                     f"{r['share_of_burn_pct']:.0f}% of spending" for r in p["rolloff"]]
            st.markdown(":red[:material/person_remove:] **Contractors leaving:** " + "; ".join(items))
        st.markdown("**Recommended actions**")
        st.markdown("\n".join(f"1. {act}" for act in p["actions"]).replace("$", "\\$"))
        team = result.member_burn[result.member_burn["product_id"] == p["product_id"]][
            ["member_id", "name", "role", "cost_type", "allocation_pct", "blended_hourly_rate", "weekly_cost",
             "contract_end_date"]].replace({"cost_type": {"FTE": "Employee"}})
        st.dataframe(team, hide_index=True, height=(len(team) + 1) * 35 + 3, column_config={
            "member_id": "ID", "name": "Person", "role": "Role", "cost_type": "Employee or contractor",
            "allocation_pct": st.column_config.NumberColumn("% of time", format="%.0f%%"),
            "blended_hourly_rate": st.column_config.NumberColumn("Hourly rate", format="$%.0f"),
            "weekly_cost": st.column_config.NumberColumn("Per week", format="$%,.0f"),
            "contract_end_date": st.column_config.DateColumn("Contract ends"),
        })


def products_view() -> None:
    st.html(ui.panel_head("Products", '<span class="sr-muted">Riskiest first</span>'))
    names = result.member_burn.drop_duplicates("member_id").set_index("member_id")["name"]
    for i, (_, p) in enumerate(P.iterrows()):
        product_section(i, p, names)


# --------------------------------------------------------------------------------------
# How it works: assumptions, what-if settings, data notes, changes, report downloads
# --------------------------------------------------------------------------------------
def settings_panel() -> None:
    with st.container(key="sr-panel-settings"):
        st.html(ui.panel_head("What-if settings", '<span class="sr-muted">Change one and every view updates</span>'))
        a, b, c = st.columns(3)
        keep = dict(persist_state="session")
        a.date_input("Forecast date", value=DEFAULTS[AS_OF_KEY], key=AS_OF_KEY, help="Every number is as of this date.", **keep)
        b.slider("Grace period (weeks)", 0, 12, DEFAULTS["buffer_weeks"], key="buffer_weeks",
                 help="Weeks after the budget period ends that still count as a warning if money runs out in them.", **keep)
        c.slider("If work slips: spending", 1.00, 2.00, DEFAULTS["slip_mult"], 0.05, format="%.2fx", key="slip_mult",
                 help="1.20x means spending is 20% higher, for extra help or overtime.", **keep)
        with st.expander("More settings"):
            a, b, c = st.columns(3)
            a.slider("If work slips: more carryover and rework", 0, 100, DEFAULTS["slip_drag"], 5, format="+%d%%", key="slip_drag",
                     help="Carryover is planned work not finished in its sprint. Rework is fixing work already marked done.", **keep)
            b.slider("Best case: more points per sprint", 0, 50, DEFAULTS["opt_uplift"], 1, format="+%d%%", key="opt_uplift", **keep)
            c.slider("Best case: less carryover and rework", 0, 100, DEFAULTS["opt_drag"], 5, format="-%d%%", key="opt_drag", **keep)
        st.toggle("Stop paying contractors when their contracts end", value=DEFAULTS["honor"], key="honor",
                  help="Points per sprint are not reduced, so the work that fits becomes a best case.", **keep)
        with st.container(horizontal=True):
            st.button("Reset to defaults", icon=":material/restart_alt:", key="reset", disabled=not settings_changed,
                      on_click=lambda: st.session_state.update(DEFAULTS))
            if not PUBLIC and st.button("Reload data", icon=":material/refresh:", key="reload"):
                st.cache_data.clear()
                st.rerun()


def reports_panel() -> None:
    with st.container(key="sr-panel-reports"):
        st.html(ui.panel_head("Reports"))
        if view_client is not None:
            st.caption(f"Your brief from the upload of {upload_record.uploaded_at_utc[:10]}. Reports use IDs such as EMP-01, "
                       "never names.")
        elif DEMO_MODE:
            st.caption("Reports use IDs such as EMP-01, never names. They download to your computer; nothing is saved here.")
        else:
            st.caption(f"Reports use IDs such as EMP-01, never names. Write reports saves to {output_dir} and sets "
                       "the baseline for this client's next \"What changed\" summary.")
        with st.container(horizontal=True):
            if CAN_WRITE and st.button("Write reports", type="primary", icon=":material/save:", key="write_reports_tab"):
                write_reports()
            st.download_button("Download the brief", fe.render_markdown_report(result, bundle, summary_text),
                               file_name=fe.REPORT_FILENAME, mime="text/markdown", icon=":material/description:")
            st.download_button("Download the numbers (CSV)", fe.forecast_table(result).to_csv(index=False),
                               file_name=fe.FORECAST_FILENAME, mime="text/csv", icon=":material/table_view:")
        if view_client is not None and (PORTAL_CLIENT is not None or IS_ADMIN):
            with st.expander("Delete " + ("my company's" if PORTAL_CLIENT else "this client's") + " data"):
                st.caption("Deletes every uploaded spreadsheet, brief and summary for this company. It can't be undone. "
                           "Sign-in access stays until we remove it. " + PRIVACY_LINK)
                if st.checkbox("Yes, delete everything", key="del_confirm") and st.button("Delete now", key="del_go"):
                    store.delete_client_data(view_client.client_id)
                    st.session_state.pop("processed_upload", None)
                    st.rerun()


def how_it_works_view() -> None:
    if result.freshness_warnings or result.issues:
        with st.container(key="sr-panel-issues"):
            st.html(ui.panel_head("Data notes", '<span class="sr-muted">Shown as found, never filled in</span>'))
            st.markdown("\n".join(f"- {x}" for x in [*result.freshness_warnings, *result.issues]))
    if PUBLIC and summary:
        summary_panel()
    with st.container(key="sr-panel-assumptions"):
        st.html(ui.panel_head("How the forecast works"))
        st.markdown("\n".join(f"- {a}" for a in cfg.assumptions()))
        fresh = f"Data from {ui.mdy(max(synced).date())}. " if synced else "The data has no sync date. "
        st.caption(fresh + f"Loaded {bundle.loaded_at_utc:%Y-%m-%d %H:%M} UTC.")
    settings_panel()
    if not PUBLIC:                       # the demo saves nothing, so there is no earlier run to compare with
        with st.container(key="sr-panel-changes"):
            st.html(ui.panel_head("What changed since the last upload" if view_client else "What changed since the last export"))
            lines = upload_record.changes if view_client is not None else result.delta_summary
            st.markdown("\n".join(f"- {line}" for line in lines).replace("$", "\\$"))
            st.markdown("**Main causes**")
            st.markdown("\n".join(f"- {line}" for line in fe.key_drivers(P)).replace("$", "\\$"))
    reports_panel()


{"Dashboard": dashboard_view, "Products": products_view, "How it works": how_it_works_view}[view or VIEWS[0]]()
if PUBLIC:
    call_to_action()
st.html(ui.footer())
