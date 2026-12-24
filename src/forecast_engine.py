"""Meskhenet AI — forecasting engine.

Layers (top to bottom):
  1. Data sources  — `CsvSource` (three CSVs) and `ExcelSource` (one .xlsx, one tab per
                     table); `resolve_source` picks one for a folder or file. A Jira /
                     Azure DevOps / Google Sheets source only needs the same three
                     methods (Stage 2).
  2. Validation    — schema + type checks; missing values become `DataIssue`s,
                     never invented defaults.
  3. Forecasting   — deterministic, pure functions over DataFrames + `ForecastConfig`.
  4. Exporters     — Markdown brief + machine-readable CSV (member_id only, no names).

CLI:
  python src/forecast_engine.py --as-of-date 2026-12-24 --cliff-buffer-weeks 2 --slip-multiplier 1.2
  python src/forecast_engine.py --data-dir ~/sprintrunway-clients/acme   # reports go to acme/output/
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "output"

REPORT_FILENAME = "runway_and_risk_report.md"
FORECAST_FILENAME = "team_runway_forecast.csv"
SNAPSHOT_FILENAME = ".last_run_snapshot.csv"

SCENARIOS = ("Base", "Optimistic", "Slip")
TIER_ORDER = {"Critical": 0, "Warning": 1, "Insufficient Data": 2, "Healthy": 3}

# Hard cap on day-by-day simulation so a near-zero burn cannot loop forever.
SIMULATION_HORIZON_DAYS = 3 * 365

# Leadership should decide renew / convert / release this long before the first contractor roll-off.
ROLLOFF_DECISION_LEAD = timedelta(weeks=2)

BUDGET_COLUMNS = [
    "product_id", "product_name", "period_start", "period_end",
    "total_annual_budget", "remaining_budget", "remaining_backlog_points",
]
# Optional budget columns. Older files without them still load; schedule checks simply don't run.
OPTIONAL_BUDGET_COLUMNS = ["target_release_note", "target_release_date", "deadline_type"]
DEADLINE_TYPES = ("Hard", "Soft")
SCHEDULE_ORDER = {"Late": 0, "At risk": 1, "Can't estimate": 2, "On track": 3, "No due date": 4}

# Example data shipped with the template uses these product IDs; uploads of it are flagged (and free on a trial).
EXAMPLE_ID_PREFIX = "EX-"

ROSTER_COLUMNS = [
    "member_id", "name", "role", "employment_type", "product_id",
    "allocation_pct", "blended_hourly_rate", "weekly_hours", "contract_end_date",
]
METRICS_COLUMNS = [
    "product_id", "sprint_length_weeks", "avg_velocity_points", "avg_throughput_items",
    "carryover_pct", "rework_pct", "active_blockers", "last_synced_utc",
]


# --------------------------------------------------------------------------------------
# Configuration & result containers
# --------------------------------------------------------------------------------------
def _day(d: date) -> str:
    """'Mar 5', the one date style used in sentences."""
    return f"{d:%b} {d.day}"


@dataclass(frozen=True)
class ForecastConfig:
    as_of_date: date = field(default_factory=date.today)
    cliff_buffer_weeks: float = 2.0
    # Slip case: multiplier on weekly burn (deadline surge / backfill cost) ...
    slip_cost_multiplier: float = 1.20
    # ... plus this relative increase in carryover/rework drag on net velocity.
    slip_drag_increase: float = 0.20
    # Optimistic case: burn equals Base; velocity uplift and drag reduction only.
    optimistic_velocity_uplift: float = 0.10
    optimistic_drag_reduction: float = 0.50
    # Documented fallbacks (logged as assumptions, never silent).
    default_weekly_hours: float = 40.0
    default_sprint_length_weeks: float = 2.0
    # Quality guardrail thresholds.
    false_velocity_carryover_pct: float = 25.0
    false_velocity_rework_pct: float = 15.0
    blocker_escalation_threshold: int = 3
    # Optional: stop contractor burn after contract_end_date (dashboard toggle).
    honor_contract_end_dates: bool = False

    def assumptions(self) -> list[str]:
        """What the model assumes, in plain words (dashboard and brief)."""
        lines = [
            f"**Date:** every number is as of {_day(self.as_of_date)}, {self.as_of_date.year}. Money left is taken as correct on that "
            "date; spending since then isn't estimated.",
            "**Spending:** each person's share of time x hourly rate x hours per week, spread evenly over the week. "
            "No timesheets.",
            "**At today's pace:** current spending, and the points each team really finishes: points planned, minus "
            "work carried over, minus work redone.",
            f"**If work slips:** spending is {self.slip_cost_multiplier - 1:.0%} higher (extra help or overtime), and "
            f"carryover and rework are {self.slip_drag_increase:.0%} worse.",
            f"**Best case:** same spending, {self.optimistic_velocity_uplift:.0%} more points per sprint and "
            f"{self.optimistic_drag_reduction:.0%} less carryover and rework.",
            f"**Money status:** Critical means money runs out before the budget period ends at today's pace. Warning "
            f"means it runs out early only if work slips, or within the {self.cliff_buffer_weeks:g}-week grace period "
            "after the budget period. Otherwise it's Healthy.",
            "**Finish date:** points left divided by the points finished per sprint. Money doesn't change this date.",
            "**Work the money won't cover:** points left, minus the points the team can finish before its money runs out.",
            f"**Velocity warning:** shown when {self.false_velocity_carryover_pct:g}% or more of planned work isn't "
            f"finished, or {self.false_velocity_rework_pct:g}% or more is redone.",
        ]
        if self.honor_contract_end_dates:
            lines.append("**Contractors leaving:** their cost stops on their contract end date. Points per sprint are not "
                         "reduced, so the work that fits is a best case.")
        else:
            lines.append("**Contractors leaving:** spending stays level because we assume each contract is renewed or "
                         "the person replaced. Contracts ending before the budget period ends, or in the grace period, "
                         "are flagged.")
        return lines


@dataclass
class DataIssue:
    source: str
    product_id: str | None
    field: str
    message: str
    row: int | None = None          # spreadsheet row, when known

    def __str__(self) -> str:
        tab = f"{self.source} tab" + (f", row {self.row}" if self.row else "")
        where = f" ({self.product_id})" if self.product_id else ""
        return f"{tab}{where}, {self.field}: {self.message}"


def _row_no(row) -> int | None:
    n = row.get("_row")
    return int(n) if n is not None and not pd.isna(n) else None


@dataclass
class InputBundle:
    budgets: pd.DataFrame
    roster: pd.DataFrame
    metrics: pd.DataFrame
    issues: list[DataIssue]
    source_label: str
    loaded_at_utc: datetime
    as_of: date | None = None       # "Today's date" from the template's Settings tab, when the file has one


@dataclass
class ForecastResult:
    config: ForecastConfig
    products: pd.DataFrame          # one row per product (summary + flags + actions)
    scenarios: pd.DataFrame         # one row per product x scenario
    member_burn: pd.DataFrame       # one row per roster allocation (includes names — dashboard only)
    issues: list[DataIssue]
    freshness_warnings: list[str]
    kpis: dict
    delta_summary: list[str]
    generated_at_utc: datetime


# --------------------------------------------------------------------------------------
# 1. Data sources (Stage 2 swap point)
# --------------------------------------------------------------------------------------
class DataSource(Protocol):
    label: str

    def budgets(self) -> pd.DataFrame: ...
    def roster(self) -> pd.DataFrame: ...
    def delivery_metrics(self) -> pd.DataFrame: ...


class CsvSource:
    """Reads the three MVP CSVs from a directory."""

    FILES = {
        "budgets": "budgets.csv",
        "roster": "roster_allocations.csv",
        "delivery_metrics": "delivery_metrics.csv",
    }

    def __init__(self, data_dir: str | Path = DEFAULT_DATA_DIR):
        self.data_dir = Path(data_dir)
        self.label = f"CSV: {self.data_dir}"

    def _read(self, key: str) -> pd.DataFrame:
        return pd.read_csv(self.data_dir / self.FILES[key], dtype=str, keep_default_na=False)

    def budgets(self) -> pd.DataFrame:
        return self._read("budgets")

    def roster(self) -> pd.DataFrame:
        return self._read("roster")

    def delivery_metrics(self) -> pd.DataFrame:
        return self._read("delivery_metrics")

    def file_mtimes(self) -> tuple[float, ...]:
        """Used by the dashboard as a cache key so CSV edits trigger a refresh."""
        return tuple((self.data_dir / f).stat().st_mtime for f in self.FILES.values())


class InputSourceError(Exception):
    """An input location can't be read as Meskhenet AI data. The message is written for the user."""


def _cell_text(value) -> str:
    """A spreadsheet cell as the text a CSV would hold: ISO dates, whole numbers without '.0'."""
    if value is None or value is pd.NaT or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, datetime):
        if value.tzinfo is None and value.time() == datetime.min.time():
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


# The template people fill in: plain-English tabs and headers, mapped here to the engine's columns.
TEMPLATE_TABS = ("Settings", "Products", "Team", "Sprints")
TEMPLATE_ADVANCED = "Advanced (optional)"
TEMPLATE_SETTINGS = {"company": "Company name", "as_of": "Today's date", "period_end": "Budget period ends",
                     "weekly_hours": "Hours per week", "sprint_length_weeks": "Sprint length (weeks)"}
TEMPLATE_HEADERS = {
    "Products": {"product_name": "Product", "total_annual_budget": "Annual budget ($)", "remaining_budget": "Money left ($)",
                 "remaining_backlog_points": "Work left (points)", "target_release_date": "Due date"},
    "Team": {"name": "Person (any label)", "role": "Role", "employment_type": "Employee or contractor",
             "product_name": "Product", "allocation_pct": "% of time", "blended_hourly_rate": "Hourly rate ($)",
             "contract_end_date": "Contract ends (contractors)"},
    "Sprints": {"product_name": "Product", "avg_velocity_points": "Points planned per sprint",
                "carryover_pct": "% not finished", "rework_pct": "% redone"},
    TEMPLATE_ADVANCED: {"product_name": "Product", "deadline_type": "Deadline type (Hard or Soft)",
                        "active_blockers": "Active blockers", "avg_throughput_items": "Items finished per sprint",
                        "period_start": "Budget period starts", "target_release_note": "Release note"},
}
TEMPLATE_SOURCES = {"budgets": "Products", "roster": "Team", "delivery_metrics": "Sprints"}
# Columns the template leaves out or keeps in Advanced (blank is fine), or asks for once in Settings (reported once there).
TEMPLATE_QUIET = {"period_start", "avg_throughput_items", "active_blockers", "period_end", "last_synced_utc"}
EXAMPLE_COMPANY = "Sample Business"      # the filled-in example's company name: how an unchanged example is recognized


def _norm(x) -> str:
    return " ".join(str(x).split())


def _tab_key(name: str) -> str:
    """'2. Products' and 'products ' both mean Products."""
    return re.sub(r"^\d+[.)]\s*", "", _norm(name)).lower()


def _from_template(sheets: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], date | None, list[DataIssue]]:
    """The template's tabs as the engine's three raw tables. Products are matched by name (any capitalization);
    people get generated IDs (EMP-01, ...), and rows with the same label are the same person."""
    notes: list[DataIssue] = []

    def pick(tab: str) -> pd.DataFrame:
        raw, out = sheets[tab], pd.DataFrame()
        found = {_norm(c).lower(): c for c in raw.columns}
        for col, header in TEMPLATE_HEADERS[tab].items():
            src = found.get(header.lower())
            if src is None and tab != TEMPLATE_ADVANCED:
                notes.append(DataIssue(tab, None, header, "column not found. Keep the header row as it is in the template"))
            out[col] = raw[src] if src is not None else pd.Series([""] * len(raw), index=raw.index, dtype=object)
        out["_row"] = raw["_row"] if "_row" in raw else pd.Series(dtype=float)
        return out

    raw = sheets["Settings"]
    answers = {_norm(r.iloc[0]).lower(): (r.iloc[1] if len(r) > 2 else "", r["_row"]) for _, r in raw.iterrows()}
    given = {k: answers.get(label.lower(), ("", None)) for k, label in TEMPLATE_SETTINGS.items()}

    def setting_date(key: str, if_blank: str) -> date | None:
        text, row = given[key]
        if _blank(text):
            notes.append(DataIssue("Settings", None, TEMPLATE_SETTINGS[key], if_blank, row))
            return None
        try:
            return date.fromisoformat(str(text)[:10])
        except ValueError:
            notes.append(DataIssue("Settings", None, TEMPLATE_SETTINGS[key],
                                   f"not a date: {text!r}. Use a date like 2027-03-31", row))
            return None

    def setting_number(key: str, default: float) -> str:
        text, row = given[key]
        try:
            if float(text) > 0:
                return str(text)
            why = f"{text!r} isn't above 0"
        except ValueError:
            why = "blank" if _blank(text) else f"not a number: {text!r}"
        notes.append(DataIssue("Settings", None, TEMPLATE_SETTINGS[key], f"{why}, so {default:g} is used", row))
        return f"{default:g}"

    as_of = setting_date("as_of", "blank, so the forecast date is the day you upload")
    period_end = setting_date("period_end", "missing, so money risk can't be worked out")
    defaults = ForecastConfig()
    hours = setting_number("weekly_hours", defaults.default_weekly_hours)
    sprint = setting_number("sprint_length_weeks", defaults.default_sprint_length_weeks)
    prefix = EXAMPLE_ID_PREFIX if _norm(given["company"][0]).lower() == EXAMPLE_COMPANY.lower() else ""

    products, team, sprints, adv = pick("Products"), pick("Team"), pick("Sprints"), pick(TEMPLATE_ADVANCED)
    names: dict[str, str] = {}

    def product_ids(df: pd.DataFrame, tab: str) -> pd.DataFrame:
        blank = df["product_name"].map(_blank).astype(bool)
        for _, r in df[blank].iterrows():
            notes.append(DataIssue(tab, None, "Product", "no product chosen, so this row isn't used", _row_no(r)))
        df = df[~blank].copy()
        df["product_name"] = [names.setdefault(_norm(n).lower(), _norm(n)) for n in df["product_name"]]
        df["product_id"] = prefix + df["product_name"].astype(str)
        return df

    products = product_ids(products, "Products")
    team, sprints = product_ids(team, "Team"), product_ids(sprints, "Sprints")
    adv = product_ids(adv, TEMPLATE_ADVANCED).drop_duplicates("product_id").set_index("product_id")
    extra = lambda df, col: df["product_id"].map(adv[col].astype(object).to_dict()).astype(object).fillna("")            # noqa: E731

    for col in ("deadline_type", "period_start", "target_release_note"):
        products[col] = extra(products, col)
    products["period_end"] = period_end.isoformat() if period_end else ""

    people: dict[str, str] = {}
    ids, kinds = [], []
    for _, r in team.iterrows():
        label = _norm(r["name"]).lower() or f"row {r['_row']}"
        ids.append(people.setdefault(label, f"EMP-{len(people) + 1:02d}"))
        kind = _norm(r["employment_type"]).lower()
        if kind in ("contractor", "vendor", "contract"):
            kinds.append("Contractor")
            continue
        kinds.append("FTE")
        if kind not in ("employee", "fte"):
            notes.append(DataIssue("Team", r["product_id"], TEMPLATE_HEADERS["Team"]["employment_type"],
                                   ("blank" if not kind else f"expected Employee or Contractor, got {r['employment_type']!r}")
                                   + ", so this person is counted as an employee", _row_no(r)))
    team["member_id"], team["employment_type"], team["weekly_hours"] = ids, kinds, hours

    sprints["sprint_length_weeks"] = sprint
    sprints["last_synced_utc"] = f"{as_of.isoformat()}T00:00:00Z" if as_of else ""
    for col in ("active_blockers", "avg_throughput_items"):
        sprints[col] = extra(sprints, col)
    return {"budgets": products, "roster": team, "delivery_metrics": sprints}, as_of, notes


def _template_issues(source: ExcelSource, issues: list[DataIssue]) -> list[DataIssue]:
    """Validation notes in the template's own words: its tab names and column headers."""
    gone = {(n.source, n.field) for n in source.notes if "column not found" in n.message}
    out = list(source.notes)
    for i in issues:
        tab = TEMPLATE_SOURCES.get(i.source, i.source)
        headers = {**TEMPLATE_HEADERS[TEMPLATE_ADVANCED], **TEMPLATE_HEADERS[tab]}
        label = headers.get(i.field, i.field)
        if (tab, label) in gone or (i.field in TEMPLATE_QUIET and i.message.startswith("missing")):
            continue                                                   # already said once
        out.append(DataIssue(tab, i.product_id, label, i.message, i.row))
    return out


class ExcelSource:
    """Reads one .xlsx workbook in either layout:
    - today's template: Settings, Products, Team, Sprints and an optional Advanced tab (see _from_template)
    - the earlier three-tab workbook: one tab per table, named like the CSV files

    Cells are converted to the same text the CSV reader produces, so validation and forecasting are
    identical for both formats. Fully blank rows (e.g. leftover formatting) are dropped.
    """

    SHEETS = {key: Path(name).stem for key, name in CsvSource.FILES.items()}

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.label = f"Workbook: {self.path.name}"
        self._tables: dict[str, pd.DataFrame] | None = None
        self.is_template = False
        self.as_of: date | None = None
        self.notes: list[DataIssue] = []        # found while reading the template's own tabs

    def _load(self) -> dict[str, pd.DataFrame]:
        if self._tables is None:
            try:
                with pd.ExcelFile(self.path, engine="openpyxl") as book:
                    missing = [s for s in self.SHEETS.values() if s not in book.sheet_names]
                    tabs = {_tab_key(n): n for n in book.sheet_names}
                    if missing and any(t.lower() in tabs for t in TEMPLATE_TABS):
                        gone = [t for t in TEMPLATE_TABS if t.lower() not in tabs]
                        if gone:
                            raise InputSourceError(f"{self.path.name} is missing tab(s): {', '.join(gone)}. "
                                                   f"Tabs found: {', '.join(book.sheet_names)}.")
                        sheets = {t: self._read_sheet(book, tabs[t.lower()], numbered=True) for t in TEMPLATE_TABS}
                        adv = tabs.get(_tab_key(TEMPLATE_ADVANCED))
                        sheets[TEMPLATE_ADVANCED] = self._read_sheet(book, adv, numbered=True) if adv else pd.DataFrame()
                        self.is_template = True
                        self._tables, self.as_of, self.notes = _from_template(sheets)
                        return self._tables
                    if missing:
                        raise InputSourceError(
                            f"{self.path.name} is missing tab(s): {', '.join(missing)}. "
                            f"Tabs found: {', '.join(book.sheet_names)}.")
                    self._tables = {key: self._read_sheet(book, sheet) for key, sheet in self.SHEETS.items()}
            except InputSourceError:
                raise
            except Exception as exc:  # corrupt, password-protected, or not really an .xlsx file
                raise InputSourceError(f"Couldn't read {self.path.name}: {exc}") from exc
        return self._tables

    @staticmethod
    def _read_sheet(book: pd.ExcelFile, sheet: str, numbered: bool = False) -> pd.DataFrame:
        raw = pd.read_excel(book, sheet_name=sheet, dtype=object)
        df = raw.map(_cell_text)
        df.columns = [str(c).strip() for c in raw.columns]
        filled = ~(df == "").all(axis=1)
        if numbered:
            df["_row"] = range(2, len(df) + 2)
        return df[filled].reset_index(drop=True)

    def budgets(self) -> pd.DataFrame:
        return self._load()["budgets"]

    def roster(self) -> pd.DataFrame:
        return self._load()["roster"]

    def delivery_metrics(self) -> pd.DataFrame:
        return self._load()["delivery_metrics"]

    def file_mtimes(self) -> tuple[float, ...]:
        return (self.path.stat().st_mtime,)


def resolve_source(location: str | Path) -> CsvSource | ExcelSource:
    """Pick the reader for a client folder or file.

    - an .xlsx file                      -> ExcelSource
    - a folder with exactly one .xlsx    -> ExcelSource (any file name)
    - a folder with the three CSVs       -> CsvSource
    Anything ambiguous or incomplete raises InputSourceError instead of guessing.
    """
    p = Path(location).expanduser()
    if p.is_file():
        if p.suffix.lower() == ".xlsx":
            return ExcelSource(p)
        raise InputSourceError(f"{p.name} isn't an .xlsx workbook. Use a folder with the three CSVs, "
                               "or one .xlsx file.")
    if not p.is_dir():
        raise InputSourceError(f"Folder not found: {p}")
    workbooks = sorted(x for x in p.iterdir()
                       if x.is_file() and x.suffix.lower() == ".xlsx" and not x.name.startswith(("~$", ".")))
    csvs = [p / name for name in CsvSource.FILES.values()]
    present = [c.name for c in csvs if c.exists()]
    if len(workbooks) > 1:
        raise InputSourceError(f"{p.name} has {len(workbooks)} workbooks ({', '.join(w.name for w in workbooks)}). "
                               "Keep exactly one so it's clear which numbers are used.")
    if workbooks and present:
        raise InputSourceError(f"{p.name} has both a workbook ({workbooks[0].name}) and CSV files "
                               f"({', '.join(present)}). Keep one format so it's clear which numbers are used.")
    if workbooks:
        return ExcelSource(workbooks[0])
    missing = [c.name for c in csvs if not c.exists()]
    if missing:
        raise InputSourceError(f"{p.name} has no .xlsx workbook and is missing {', '.join(missing)}.")
    return CsvSource(p)


def default_output_dir(location: str | Path) -> Path:
    """Where reports and the 'What Changed' baseline go: output/ for the bundled sample data,
    otherwise <client folder>/output so clients never overwrite each other."""
    p = Path(location).expanduser().resolve()
    folder = p.parent if p.suffix.lower() == ".xlsx" else p
    return DEFAULT_OUTPUT_DIR if folder == DEFAULT_DATA_DIR.resolve() else folder / "output"


# --------------------------------------------------------------------------------------
# 2. Validation
# --------------------------------------------------------------------------------------
def _blank(value) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or str(value).strip() == ""


def _require_columns(df: pd.DataFrame, required: list[str], source: str, issues: list[DataIssue]) -> pd.DataFrame:
    missing = [c for c in required if c not in df.columns]
    for col in missing:
        issues.append(DataIssue(source, None, col, "required column missing from input"))
    df = df.copy()
    for col in missing:
        df[col] = ""
    return df


def _parse_numeric(df, cols, source, issues, id_col="product_id", allow_blank=()):
    for col in cols:
        parsed = []
        for _, row in df.iterrows():
            raw = row[col]
            if _blank(raw):
                if col not in allow_blank:
                    issues.append(DataIssue(source, row.get(id_col) or None, col, "missing value", _row_no(row)))
                parsed.append(float("nan"))
                continue
            try:
                parsed.append(float(str(raw).replace(",", "").replace("$", "")))
            except ValueError:
                issues.append(DataIssue(source, row.get(id_col) or None, col, f"not a number: {raw!r}", _row_no(row)))
                parsed.append(float("nan"))
        df[col] = pd.Series(parsed, index=df.index, dtype="float64")
    return df


def _parse_dates(df, cols, source, issues, id_col="product_id", allow_blank=()):
    for col in cols:
        parsed = []
        for _, row in df.iterrows():
            raw = row[col]
            if _blank(raw):
                if col not in allow_blank:
                    issues.append(DataIssue(source, row.get(id_col) or None, col, "missing date", _row_no(row)))
                parsed.append(None)
                continue
            try:
                parsed.append(date.fromisoformat(str(raw).strip()[:10]))
            except ValueError:
                issues.append(DataIssue(source, row.get(id_col) or None, col, f"not a date: {raw!r}. Use a date like 2027-03-31", _row_no(row)))
                parsed.append(None)
        df[col] = pd.Series(parsed, index=df.index, dtype="object")
    return df


def _flag_fractions(df, cols, source, issues, label_col=None):
    """0–100 columns holding a value between 0 and 1 usually mean a spreadsheet percent cell
    (32% is stored as 0.32). Flag it; never rescale it."""
    for col in cols:
        for _, row in df.iterrows():
            v = row[col]
            if pd.notna(v) and 0 < v < 1:
                who = f"{row[label_col]} " if label_col else ""
                issues.append(DataIssue(source, row.get("product_id") or None, col,
                                        f"{who}value {v:g} looks like a fraction; this column expects 0 to 100 "
                                        "(32 means 32%). Used as-is.", _row_no(row)))


def _parse_release(df: pd.DataFrame, issues: list[DataIssue]) -> pd.DataFrame:
    """Optional due date + Hard/Soft deadline. A blank due date is surfaced (never guessed) when the column exists."""
    if "target_release_date" in df.columns:
        for _, row in df.iterrows():
            if _blank(row["target_release_date"]):
                issues.append(DataIssue("budgets", row.get("product_id") or None, "target_release_date",
                                        "no due date, so the schedule isn't checked", _row_no(row)))
        df = _parse_dates(df, ["target_release_date"], "budgets", issues, allow_blank=("target_release_date",))
    else:
        df["target_release_date"] = pd.Series([None] * len(df), index=df.index, dtype="object")
    kinds = []
    for _, row in df.iterrows():
        raw = row["deadline_type"] if "deadline_type" in df.columns else None
        if _blank(raw):
            kinds.append(None)
            continue
        kind = str(raw).strip().capitalize()
        if kind not in DEADLINE_TYPES:
            issues.append(DataIssue("budgets", row.get("product_id") or None, "deadline_type",
                                    f"expected Hard or Soft, got {raw!r}; treated as not set"))
            kind = None
        kinds.append(kind)
    df["deadline_type"] = pd.Series(kinds, index=df.index, dtype="object")
    return df


def is_example_data(budgets: pd.DataFrame, every: bool = False) -> bool:
    """True when product IDs come from the template's example (any of them, or all of them with every=True)."""
    ids = [str(x) for x in budgets.get("product_id", pd.Series(dtype=str)) if not _blank(x)]
    hits = [i.upper().startswith(EXAMPLE_ID_PREFIX) for i in ids]
    return bool(ids) and (all(hits) if every else any(hits))


def validate_budgets(raw: pd.DataFrame, issues: list[DataIssue]) -> pd.DataFrame:
    df = _require_columns(raw, BUDGET_COLUMNS, "budgets", issues)
    df = _parse_numeric(df, ["total_annual_budget", "remaining_budget", "remaining_backlog_points"], "budgets", issues)
    df = _parse_dates(df, ["period_start", "period_end"], "budgets", issues)
    df = _parse_release(df, issues)
    dupes = df["product_id"][df["product_id"].duplicated()].unique()
    for pid in dupes:
        issues.append(DataIssue("budgets", pid, "product_id", "duplicate product row; first row used"))
    return df.drop_duplicates("product_id", keep="first").reset_index(drop=True)


def validate_roster(raw: pd.DataFrame, cfg: ForecastConfig, issues: list[DataIssue]) -> pd.DataFrame:
    df = _require_columns(raw, ROSTER_COLUMNS, "roster", issues)
    start = len(issues)
    df = _parse_numeric(df, ["allocation_pct", "blended_hourly_rate"], "roster", issues, id_col="product_id")
    for i in issues[start:]:                              # say what the gap does to the forecast
        i.message += ". Spending for this product can't be worked out until this is filled in"
    _flag_fractions(df, ["allocation_pct"], "roster", issues, label_col="member_id")
    df = _parse_numeric(df, ["weekly_hours"], "roster", issues, allow_blank=("weekly_hours",))
    filled = df["weekly_hours"].isna()
    for _, row in df[filled].iterrows():
        issues.append(DataIssue("roster", row["product_id"], "weekly_hours",
                                f"{row['member_id']} blank, so the default of {cfg.default_weekly_hours:g} hours a week is used"))
    df.loc[filled, "weekly_hours"] = cfg.default_weekly_hours
    df = _parse_dates(df, ["contract_end_date"], "roster", issues, allow_blank=("contract_end_date",))
    df["employment_type"] = df["employment_type"].astype(str).str.strip()
    df["is_contractor"] = df["employment_type"].str.lower().isin(["contractor", "vendor", "contract"])

    for _, row in df.iterrows():
        if row["is_contractor"] and row["contract_end_date"] is None:
            issues.append(DataIssue("roster", row["product_id"], "contract_end_date",
                                    f"{row['member_id']} is a contractor with no contract end date, so we can't tell when they leave",
                                    _row_no(row)))
    totals = df.groupby("member_id")["allocation_pct"].sum()
    for mid, total in totals.items():
        if total > 100:
            issues.append(DataIssue("roster", None, "allocation_pct", f"{mid} allocated {total:g}% in total (>100%)"))
    return df


def validate_metrics(raw: pd.DataFrame, cfg: ForecastConfig, issues: list[DataIssue]) -> pd.DataFrame:
    df = _require_columns(raw, METRICS_COLUMNS, "delivery_metrics", issues)
    df = _parse_numeric(df, ["avg_velocity_points", "avg_throughput_items", "carryover_pct", "rework_pct",
                             "active_blockers"], "delivery_metrics", issues)
    _flag_fractions(df, ["carryover_pct", "rework_pct"], "delivery_metrics", issues)
    df = _parse_numeric(df, ["sprint_length_weeks"], "delivery_metrics", issues, allow_blank=("sprint_length_weeks",))
    filled = df["sprint_length_weeks"].isna()
    for _, row in df[filled].iterrows():
        issues.append(DataIssue("delivery_metrics", row["product_id"], "sprint_length_weeks",
                                f"blank, so the default of {cfg.default_sprint_length_weeks:g} weeks is used"))
    df.loc[filled, "sprint_length_weeks"] = cfg.default_sprint_length_weeks

    synced = []
    for _, row in df.iterrows():
        raw_ts = row["last_synced_utc"]
        if _blank(raw_ts):
            issues.append(DataIssue("delivery_metrics", row["product_id"], "last_synced_utc", "missing sync date"))
            synced.append(None)
            continue
        try:
            ts = datetime.fromisoformat(str(raw_ts).strip().replace("Z", "+00:00"))
            synced.append(ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc))
        except ValueError:
            issues.append(DataIssue("delivery_metrics", row["product_id"], "last_synced_utc", f"invalid timestamp: {raw_ts!r}"))
            synced.append(None)
    df["last_synced_utc"] = pd.Series(synced, index=df.index, dtype="object")
    return df.drop_duplicates("product_id", keep="first").reset_index(drop=True)


def load_all(source: DataSource | str | Path = DEFAULT_DATA_DIR, cfg: ForecastConfig | None = None) -> InputBundle:
    cfg = cfg or ForecastConfig()
    if isinstance(source, (str, Path)):
        source = resolve_source(source)
    issues: list[DataIssue] = []
    budgets = validate_budgets(source.budgets(), issues)
    roster = validate_roster(source.roster(), cfg, issues)
    metrics = validate_metrics(source.delivery_metrics(), cfg, issues)
    template = isinstance(source, ExcelSource) and source.is_template
    if budgets.empty:
        raise InputSourceError(f"The {'Products tab' if template else 'budgets table'} has no rows yet. "
                               "Add at least one product.")
    if roster.empty:
        raise InputSourceError(f"The {'Team tab' if template else 'roster_allocations table'} has no rows yet. "
                               "Add at least one person.")

    known = set(budgets["product_id"])
    for pid in sorted(set(roster["product_id"]) - known):
        issues.append(DataIssue("roster", pid, "product_id", f"this product isn't in the {'Products tab' if template else 'budgets table'}, so these people aren't counted"))
    for pid in sorted(set(metrics["product_id"]) - known):
        issues.append(DataIssue("delivery_metrics", pid, "product_id", f"this product isn't in the {'Products tab' if template else 'budgets table'}, so its sprint numbers aren't used"))
    for pid in sorted(known - set(roster["product_id"])):
        issues.append(DataIssue("roster", pid, "allocations", "nobody is assigned, so spending can't be worked out"))
    for pid in sorted(known - set(metrics["product_id"])):
        issues.append(DataIssue("delivery_metrics", pid, "metrics", "no sprint numbers, so finish dates can't be worked out"))

    if template:
        issues = _template_issues(source, issues)
    return InputBundle(budgets, roster, metrics, issues, source.label, datetime.now(timezone.utc),
                       getattr(source, "as_of", None))


def file_as_of(location: str | Path) -> date | None:
    """The date typed in the template's Settings tab, or None (older workbooks, CSVs, unreadable files)."""
    try:
        source = resolve_source(location)
        if isinstance(source, ExcelSource):
            source.budgets()
            return source.as_of
    except InputSourceError:
        pass
    return None


# --------------------------------------------------------------------------------------
# 3. Forecasting (pure functions)
# --------------------------------------------------------------------------------------
def compute_member_burn(roster: pd.DataFrame, metrics: pd.DataFrame) -> pd.DataFrame:
    """Per-allocation weekly and sprint cost, tagged FTE vs Contractor."""
    df = roster.copy()
    df["weekly_cost"] = (df["allocation_pct"] / 100.0) * df["blended_hourly_rate"] * df["weekly_hours"]
    sprint_len = metrics.set_index("product_id")["sprint_length_weeks"]
    df["sprint_length_weeks"] = df["product_id"].map(sprint_len)
    df["sprint_cost"] = df["weekly_cost"] * df["sprint_length_weeks"]
    df["cost_type"] = df["is_contractor"].map({True: "Contractor", False: "FTE"})
    return df


def missing_cost_ids(member_burn: pd.DataFrame, pid: str) -> list[str]:
    """People on this product whose weekly cost isn't known (blank or unreadable rate or % of time)."""
    here = member_burn[(member_burn["product_id"] == pid) & member_burn["weekly_cost"].isna()]
    return list(dict.fromkeys(here["member_id"]))


def compute_product_burn(member_burn: pd.DataFrame, product_ids: list[str]) -> pd.DataFrame:
    """Weekly burn per product. NaN (never a partial total) when nobody is assigned or anyone's cost is unknown."""
    weekly = member_burn.pivot_table(index="product_id", columns="cost_type", values="weekly_cost",
                                     aggfunc="sum", fill_value=0.0)
    out = pd.DataFrame(index=pd.Index(product_ids, name="product_id"))
    out["fte_weekly_burn"] = weekly.get("FTE", pd.Series(dtype=float)).reindex(out.index).fillna(0.0)
    out["contractor_weekly_burn"] = weekly.get("Contractor", pd.Series(dtype=float)).reindex(out.index).fillna(0.0)
    known = [pid in set(member_burn["product_id"]) and not missing_cost_ids(member_burn, pid) for pid in out.index]
    out.loc[[not k for k in known], ["fte_weekly_burn", "contractor_weekly_burn"]] = float("nan")
    out["burn_known"] = known
    out["weekly_burn"] = out["fte_weekly_burn"] + out["contractor_weekly_burn"]
    out["contractor_share_pct"] = (out["contractor_weekly_burn"] / out["weekly_burn"].where(out["weekly_burn"] > 0) * 100)
    return out.reset_index()


def net_velocity(velocity: float, carryover_pct: float, rework_pct: float,
                 velocity_mult: float = 1.0, drag_mult: float = 1.0) -> float:
    """velocity x (1 - carryover) x (1 - rework), with scenario multipliers; drag capped at 95%."""
    if any(pd.isna(v) for v in (velocity, carryover_pct, rework_pct)):
        return float("nan")
    carry = min(carryover_pct / 100.0 * drag_mult, 0.95)
    rework = min(rework_pct / 100.0 * drag_mult, 0.95)
    return velocity * velocity_mult * (1 - carry) * (1 - rework)


def daily_burn_schedule(members: pd.DataFrame, as_of: date, horizon_days: int,
                        burn_mult: float, honor_contract_end: bool) -> list[float]:
    """Daily spend for day d = as_of + d. Contractors billed through contract_end_date inclusive."""
    schedule = [0.0] * horizon_days
    for _, m in members.iterrows():
        daily = m["weekly_cost"] / 7.0 * burn_mult
        if pd.isna(daily) or daily == 0:
            continue
        end = m["contract_end_date"] if (honor_contract_end and m["is_contractor"]) else None
        last_day = horizon_days if end is None else max(0, min(horizon_days, (end - as_of).days + 1))
        for d in range(last_day):
            schedule[d] += daily
    return schedule


def simulate_runway(remaining_budget: float, schedule: list[float]) -> float | None:
    """Fractional days until cumulative spend >= remaining budget; None if not within horizon."""
    if pd.isna(remaining_budget):
        return None
    if remaining_budget <= 0:
        return 0.0
    spent = 0.0
    for d, burn in enumerate(schedule):
        if burn > 0 and spent + burn >= remaining_budget:
            return d + (remaining_budget - spent) / burn
        spent += burn
    return None


def scenario_parameters(cfg: ForecastConfig) -> dict[str, dict[str, float]]:
    return {
        "Base": {"burn_mult": 1.0, "velocity_mult": 1.0, "drag_mult": 1.0},
        "Optimistic": {"burn_mult": 1.0, "velocity_mult": 1.0 + cfg.optimistic_velocity_uplift,
                       "drag_mult": 1.0 - cfg.optimistic_drag_reduction},
        "Slip": {"burn_mult": cfg.slip_cost_multiplier, "velocity_mult": 1.0,
                 "drag_mult": 1.0 + cfg.slip_drag_increase},
    }


def project_scenarios(budgets: pd.DataFrame, metrics: pd.DataFrame, member_burn: pd.DataFrame,
                      product_burn: pd.DataFrame, cfg: ForecastConfig) -> pd.DataFrame:
    """One row per product x scenario: burn, depletion date, runway variance, scope fit."""
    as_of = cfg.as_of_date
    m_idx = metrics.set_index("product_id")
    pb_idx = product_burn.set_index("product_id")
    rows = []
    for _, b in budgets.iterrows():
        pid = b["product_id"]
        period_end: date | None = b["period_end"]
        members = member_burn[member_burn["product_id"] == pid]
        met = m_idx.loc[pid] if pid in m_idx.index else None
        sprint_len = met["sprint_length_weeks"] if met is not None else float("nan")
        days_to_pe = (period_end - as_of).days if period_end else None
        horizon = max(SIMULATION_HORIZON_DAYS, (days_to_pe or 0) + 1)

        for scen, p in scenario_parameters(cfg).items():
            schedule = daily_burn_schedule(members, as_of, horizon, p["burn_mult"], cfg.honor_contract_end_dates)
            fte = pb_idx.loc[pid, "fte_weekly_burn"] * p["burn_mult"]
            con = pb_idx.loc[pid, "contractor_weekly_burn"] * p["burn_mult"]
            burn_known = bool(pb_idx.loc[pid, "burn_known"])
            runway_days = simulate_runway(b["remaining_budget"], schedule) if burn_known else None
            depletion = as_of + timedelta(days=math.floor(runway_days)) if runway_days is not None else None

            spend_to_pe = sum(schedule[: max(days_to_pe, 0)]) if days_to_pe is not None and burn_known else float("nan")
            gap_at_pe = b["remaining_budget"] - spend_to_pe  # + surplus / - shortfall at period_end
            variance_days = (depletion - period_end).days if (depletion and period_end) else None

            nv = float("nan")
            if met is not None:
                nv = net_velocity(met["avg_velocity_points"], met["carryover_pct"], met["rework_pct"],
                                  p["velocity_mult"], p["drag_mult"])
            affordable_sprints = (runway_days / 7.0 / sprint_len) if (runway_days is not None and sprint_len > 0) else float("nan")
            deliverable = affordable_sprints * nv
            backlog = b["remaining_backlog_points"]
            unfunded = max(backlog - deliverable, 0.0) if not (pd.isna(backlog) or pd.isna(deliverable)) else float("nan")

            # Time to finish the backlog at this scenario's net velocity (independent of money).
            sprints_needed, completion = float("nan"), None
            if not pd.isna(backlog) and nv > 0 and sprint_len > 0:
                sprints_needed = backlog / nv
                completion = as_of + timedelta(days=math.floor(sprints_needed * sprint_len * 7))   # the day it happens, like depletion
            due: date | None = b["target_release_date"]
            sched_var = (completion - due).days if (completion and due) else None

            rows.append({
                "product_id": pid,
                "scenario": scen,
                "weekly_burn": fte + con,
                "sprint_burn": (fte + con) * sprint_len,
                "fte_weekly_burn": fte,
                "contractor_weekly_burn": con,
                "runway_days": runway_days,
                "runway_weeks": runway_days / 7.0 if runway_days is not None else None,
                "projected_depletion_date": depletion,
                "runway_variance_days": variance_days,
                "runway_variance_weeks": variance_days / 7.0 if variance_days is not None else None,
                "spend_to_period_end": spend_to_pe,
                "budget_gap_at_period_end": gap_at_pe,
                "effective_net_velocity": nv,
                "affordable_sprints": affordable_sprints,
                "deliverable_points": deliverable,
                "remaining_backlog_points": backlog,
                "unfunded_backlog_points": unfunded,
                "sprints_to_complete": sprints_needed,
                "projected_completion_date": completion,
                "schedule_variance_days": sched_var,
            })
    return pd.DataFrame(rows)


def flag_false_velocity(metrics_row, cfg: ForecastConfig) -> str | None:
    if metrics_row is None:
        return None
    c, r = metrics_row["carryover_pct"], metrics_row["rework_pct"]
    if pd.isna(c) or pd.isna(r):
        return None
    if c >= cfg.false_velocity_carryover_pct or r >= cfg.false_velocity_rework_pct:
        return (f"{metrics_row['avg_velocity_points']:g} points are planned per sprint, but {c:g}% isn't finished "
                f"and {r:g}% is redone")
    return None


def flag_context_switching(member_burn: pd.DataFrame, pid: str, names: dict[str, str] | None = None) -> list[dict]:
    """Members on this product with allocation < 100%, and where the rest of their time goes."""
    out = []
    here = member_burn[(member_burn["product_id"] == pid) & (member_burn["allocation_pct"] < 100)]
    for _, m in here.iterrows():
        others = member_burn[(member_burn["member_id"] == m["member_id"]) & (member_burn["product_id"] != pid)]
        total = member_burn.loc[member_burn["member_id"] == m["member_id"], "allocation_pct"].sum()
        out.append({
            "member_id": m["member_id"], "name": m["name"], "role": m["role"],
            "allocation_pct": m["allocation_pct"],
            "other_products": [(names or {}).get(x, x) for x in others["product_id"]],
            "unallocated_pct": max(100 - total, 0),
        })
    return out


def flag_contractor_rolloff(member_burn: pd.DataFrame, pid: str, period_end: date | None,
                            product_weekly_burn: float, buffer_weeks: float = 0.0) -> list[dict]:
    """Contractors whose contract ends before period_end, or inside the grace period that follows it."""
    if period_end is None:
        return []
    buffer_end = period_end + timedelta(weeks=buffer_weeks)
    rows = member_burn[(member_burn["product_id"] == pid) & member_burn["is_contractor"]]
    out = []
    for _, m in rows.iterrows():
        end = m["contract_end_date"]
        if end is not None and (end < period_end or (buffer_weeks > 0 and end <= buffer_end)):
            out.append({
                "member_id": m["member_id"], "name": m["name"], "role": m["role"],
                "contract_end_date": end,
                "in_buffer": end >= period_end,
                "weekly_cost": m["weekly_cost"],
                "share_of_burn_pct": (m["weekly_cost"] / product_weekly_burn * 100) if product_weekly_burn else float("nan"),
            })
    return sorted(out, key=lambda x: x["contract_end_date"])


def classify_cliff_risk(base_depletion: date | None, slip_depletion: date | None,
                        period_end: date | None, cfg: ForecastConfig, has_data: bool) -> tuple[str, str]:
    if not has_data or period_end is None:
        return "Insufficient Data", "Budget, spending or period end is missing, so money risk can't be assessed."
    grace = f"{cfg.cliff_buffer_weeks:g}-week grace period"
    if base_depletion is not None and base_depletion < period_end:
        days = (period_end - base_depletion).days
        return "Critical", (f"At today's pace, money runs out {_day(base_depletion)}, {days} day{'s' if days != 1 else ''} "
                            "before the budget period ends.")
    if slip_depletion is not None and slip_depletion < period_end:
        lasts = f" At today's pace it lasts to {_day(base_depletion)}, {base_depletion.year}." if base_depletion else ""
        return "Warning", f"If work slips, money runs out {_day(slip_depletion)}, before the budget period ends.{lasts}"
    if base_depletion is not None and base_depletion <= period_end + timedelta(weeks=cfg.cliff_buffer_weeks):
        return "Warning", f"At today's pace, money runs out {_day(base_depletion)}, {base_depletion.year}, inside the {grace}."
    return "Healthy", (f"Money lasts past the {grace} at today's pace, and past the budget period if work slips.")


def weeks_text(days: int) -> str:
    """Plain-English gap: '4 days', '~1 week', '~3 weeks'."""
    days = abs(int(days))
    if days < 7:
        return f"{days} day{'s' if days != 1 else ''}"
    w = round(days / 7)
    return f"~{w} week{'s' if w != 1 else ''}"


def classify_schedule(base_done: date | None, slip_done: date | None, due: date | None,
                      period_end: date | None, deadline_type: str | None) -> tuple[str, str]:
    """On track / At risk / Late against the due date. Separate from the money risk tier."""
    if due is None:
        return "No due date", ""
    if base_done is None:
        return "Can't estimate", "Velocity, sprint length or backlog is missing, so the finish date can't be estimated."
    kind = f"{deadline_type.lower()} " if deadline_type else ""
    if base_done > due:
        reason = (f"At today's pace, finishes {_day(base_done)}, {base_done.year}, {weeks_text((base_done - due).days)} after the "
                  f"{kind}due date ({_day(due)}, {due.year}).")
        status = "Late"
    elif slip_done is not None and slip_done > due:
        reason = (f"On time at today's pace (finishes {_day(base_done)}, {base_done.year}), but finishes {_day(slip_done)}, {slip_done.year} if "
                  f"work slips, {weeks_text((slip_done - due).days)} after the {kind}due date ({_day(due)}, {due.year}).")
        status = "At risk"
    else:
        reason = (f"Finishes {_day(base_done)}, {base_done.year}, {weeks_text((due - base_done).days)} before the {kind}due date "
                  f"({_day(due)}, {due.year}), even if work slips.")
        status = "On track"
    if period_end is not None and due > period_end:
        reason += (f" The due date is after the budget period ends ({_day(period_end)}, {period_end.year}); "
                   "next period's funding isn't in this forecast.")
    return status, reason


def points_by_due(backlog: float, net_vel: float, sprint_len: float, as_of: date, due: date | None,
                  depletion: date | None) -> tuple[float, float]:
    """(points deliverable by the due date or when money runs out, whichever is first; points to cut)."""
    if due is None or pd.isna(backlog) or pd.isna(net_vel) or pd.isna(sprint_len) or sprint_len <= 0:
        return float("nan"), float("nan")
    stop = min(due, depletion) if depletion is not None else due
    deliverable = max((stop - as_of).days, 0) / 7.0 / sprint_len * net_vel
    return deliverable, max(backlog - deliverable, 0.0)


def has_flag(value) -> bool:
    """True for a non-empty flag; DataFrames coerce a None flag to NaN, which is truthy."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return False
    return bool(value)


def _money(x: float) -> str:
    if pd.isna(x):
        return "n/a"
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.0f}"


@dataclass(frozen=True)
class Decision:
    """One dated leadership decision. The decisions list, the brief and the Claude summary all read these."""
    due: date
    kind: str                       # contractors | scope | bridge | contingency | surplus
    product_ids: tuple[str, ...]
    names: tuple[str, ...]
    tier: str
    amount: float | None = None     # dollars
    points: float | None = None
    member_ids: tuple[str, ...] = ()


DECISION_ORDER = {"contractors": 0, "scope": 1, "bridge": 2, "contingency": 3, "surplus": 4}


def _real(x) -> bool:
    return x is not None and not pd.isna(x)


def product_decisions(p, as_of: date) -> list[Decision]:
    """The one rule for deadlines on a single product:
    - contractors: two weeks before the first contract ends
    - scope cut (Late product): same day as its contractor decision, but never later than two weeks before the due
      date (today if that has passed)
    - bridge funding and slip contingency: by the date money runs out if work slips
    """
    ids, names, tier = (p["product_id"],), (p.get("display_name") or p["product_id"],), p["risk_tier"]
    out: list[Decision] = []
    contractors_due = None
    if p["rolloff"]:
        contractors_due = min(r["contract_end_date"] for r in p["rolloff"]) - ROLLOFF_DECISION_LEAD
        out.append(Decision(contractors_due, "contractors", ids, names, tier,
                            member_ids=tuple(r["member_id"] for r in p["rolloff"])))
    if p.get("schedule_status") == "Late" and _real(p.get("target_release_date")):
        cut = p.get("points_to_cut_for_due_date")
        by_due = max(p["target_release_date"] - ROLLOFF_DECISION_LEAD, as_of)
        out.append(Decision(min(contractors_due or by_due, by_due), "scope",
                            ids, names, tier, points=float(cut) if _real(cut) and cut > 0 else None))
    base_gap, slip_gap = p["base_gap_at_period_end"], p["slip_gap_at_period_end"]
    by = p["slip_depletion_date"] if _real(p["slip_depletion_date"]) else p["base_depletion_date"]
    if tier == "Critical" and _real(base_gap) and base_gap < 0 and _real(by):
        out.append(Decision(by, "bridge", ids, names, tier, amount=float(-base_gap)))
    elif tier == "Warning" and _real(slip_gap) and slip_gap < 0 and _real(by):
        out.append(Decision(by, "contingency", ids, names, tier, amount=float(-slip_gap)))
    return out


def leadership_decisions(products: pd.DataFrame, as_of: date) -> list[Decision]:
    """Every dated decision, soonest first. Money left over in Healthy products is decided by period end."""
    out = [d for _, p in products.iterrows() for d in product_decisions(p, as_of)]
    spare = products[(products["risk_tier"] == "Healthy") & (products["base_gap_at_period_end"].fillna(0) > 0)
                     & products["period_end"].notna()]
    if len(spare):
        out.append(Decision(max(spare["period_end"]), "surplus", tuple(spare["product_id"]), tuple(spare["display_name"]),
                            "Healthy", amount=float(spare["base_gap_at_period_end"].sum())))
    return sorted(out, key=lambda d: (d.due, DECISION_ORDER[d.kind]))


def join_names(names) -> str:
    """'Product 3 and 4' style lists: 'Products 3 and 4', 'Portal, Billing and Reports'."""
    names = list(names)
    if len(names) > 1 and all(re.fullmatch(r"Product \S+", n) for n in names):
        names = [n.removeprefix("Product ") for n in names]
        names[0] = f"Products {names[0]}"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def decision_text(d: Decision, products: pd.DataFrame) -> str:
    """The decision as one plain sentence. Says how many contractors, never who (IDs are in the product details)."""
    p = products[products["product_id"] == d.product_ids[0]].iloc[0]
    who = join_names(d.names)
    day = _day
    if d.kind == "contractors":
        n = len(d.member_ids)
        return f"{who}: renew, convert or release {n} contractor{'s' if n != 1 else ''}"
    if d.kind == "scope":
        due, hard = day(p["target_release_date"]), p.get("deadline_type") == "Hard"
        fix = f"cut about {d.points:.0f} points" if d.points else "re-plan the scope"
        return f"{who}: {fix} or " + (f"add capacity to meet its hard {due} deadline" if hard else f"move its {due} due date")
    if d.kind == "bridge":
        return f"{who}: approve {_money(d.amount)} to reach {day(p['period_end'])}, or plan a wind-down"
    if d.kind == "contingency":
        return f"{who}: set aside {_money(d.amount)} in case work slips"
    return f"{who}: keep or move the {_money(d.amount)} left over"


def recommend_actions(p: dict, cfg: ForecastConfig) -> list[str]:
    """Rule-based PO / Leadership actions. Uses member_id only (export-safe). Dates come from product_decisions."""
    acts: list[str] = []
    tier = p["risk_tier"]
    if p.get("missing_cost_ids"):
        acts.append(f"PO: fill in the missing hourly rate or % of time for {join_names(p['missing_cost_ids'])}, then run the "
                    "forecast again.")
    base_gap, slip_gap = p["base_gap_at_period_end"], p["slip_gap_at_period_end"]
    when = {d.kind: d for d in product_decisions(p, cfg.as_of_date)}
    if "contractors" in when:
        d = when["contractors"]
        first = min(r["contract_end_date"] for r in p["rolloff"])
        acts.append(f"Leadership: by {_day(d.due)}, decide to renew, convert or release {', '.join(d.member_ids)} "
                    f"(first contract ends {_day(first)}). Start handing over what they know now.")
    if "bridge" in when:
        acts.append(f"Leadership: by {_day(when['bridge'].due)}, approve at least {_money(-base_gap)} to reach the period "
                    f"end ({_money(-slip_gap)} if work slips), or plan a controlled wind-down.")
    elif "contingency" in when:
        acts.append(f"Leadership: by {_day(when['contingency'].due)}, set aside {_money(-slip_gap)} in case work slips.")
    elif tier == "Warning":
        acts.append("Leadership: confirm next period's funding before this budget period ends. Money runs out inside "
                    "the grace period.")
    if not pd.isna(p["base_unfunded_points"]) and p["base_unfunded_points"] > 0:
        acts.append(f"PO: cut or defer about {p['base_unfunded_points']:.0f} of {p['remaining_backlog_points']:.0f} "
                    "points the money won't cover. Put the must-have items first.")
    status, due = p.get("schedule_status"), p.get("target_release_date")
    if status in ("Late", "At risk") and due is not None:
        hard = p.get("deadline_type") == "Hard"
        cut, backlog = p.get("points_to_cut_for_due_date"), p["remaining_backlog_points"]
        if status == "Late":
            late = weeks_text(p["base_schedule_variance_days"])
            by = f"by {_day(when['scope'].due)}, "
            fix = (f"cut about {cut:.0f} of {backlog:.0f} points" if not pd.isna(cut) and cut > 0
                   else "re-plan the scope")
            if hard:
                acts.append(f"Leadership: the hard {_day(due)} deadline is missed by {late} at today's pace. "
                            f"{by.capitalize()}{fix} or add capacity.")
            else:
                acts.append(f"PO: {by}{fix}, or move the {_day(due)} due date. At today's pace the work is {late} late.")
        else:
            late = weeks_text(p["slip_schedule_variance_days"])
            if hard:
                acts.append(f"Leadership: the hard {_day(due)} deadline holds at today's pace but is missed by {late} if "
                            "work slips. Put must-haves first and hold back some capacity.")
            else:
                acts.append(f"PO: on time for {_day(due)} at today's pace, {late} late if work slips. "
                            "Put must-haves first.")
    if has_flag(p["false_velocity"]):
        acts.append("PO / Scrum Master: find out why work is carried over or redone, and limit work in progress before "
                    "taking on more scope.")
    if p["context_switching"]:
        ids = ", ".join(c["member_id"] for c in p["context_switching"])
        acts.append(f"Leadership: review people split across products ({ids}) and combine their work where possible.")
    if not pd.isna(p["active_blockers"]) and p["active_blockers"] >= cfg.blocker_escalation_threshold:
        acts.append(f"PO: raise {p['active_blockers']:.0f} active blockers at the next leadership sync.")
    if tier == "Healthy" and not pd.isna(base_gap) and base_gap > 0:
        acts.append(f"Leadership: by {_day(p['period_end'])}, decide whether to keep the {_money(base_gap)} left over or "
                    "move it to an at-risk product.")
    return acts or ["No action needed. Keep watching."]


def check_freshness(metrics: pd.DataFrame, as_of: date) -> list[str]:
    warnings = []
    for _, row in metrics.iterrows():
        ts = row["last_synced_utc"]
        if ts is None:
            warnings.append(f"{row['product_id']}: no sync date, so we can't tell how fresh the data is.")
        elif ts.date() != as_of:
            diff = (as_of - ts.date()).days
            direction = "after" if diff > 0 else "before"
            warnings.append(f"{row['product_id']}: the forecast date {as_of} is {abs(diff)} day(s) {direction} the data's date "
                            f"({ts:%Y-%m-%d}). Money left is not adjusted for the gap.")
    return warnings


def compute_delta(products: pd.DataFrame, snapshot_path: Path) -> list[str]:
    """Compare against the last exported run. Never invents a baseline."""
    if not snapshot_path.exists():
        return ["This is the first saved run, so there is nothing to compare yet."]
    prev = pd.read_csv(snapshot_path, dtype={"product_id": str})
    prev = prev.set_index("product_id")
    lines: list[str] = []
    prev_asof = prev["as_of_date"].iloc[0] if "as_of_date" in prev.columns and len(prev) else "unknown"
    for _, p in products.iterrows():
        pid, name = p["product_id"], p["display_name"]
        if pid not in prev.index:
            lines.append(f"{name}: new product since last run.")
            continue
        q = prev.loc[pid]
        bits = []
        db = p["remaining_budget"] - q["remaining_budget"]
        if abs(db) >= 1:
            bits.append(f"money left {'+' if db > 0 else ''}{_money(db)}")
        dw = p["base_weekly_burn"] - q["base_weekly_burn"]
        if abs(dw) >= 1:
            bits.append(f"weekly spending {'+' if dw > 0 else ''}{_money(dw)}")
        if pd.notna(q.get("base_depletion_date")) and p["base_depletion_date"] is not None:
            shift = (p["base_depletion_date"] - date.fromisoformat(str(q["base_depletion_date"]))).days
            if shift:
                bits.append(f"run-out date {'+' if shift > 0 else ''}{shift} days")
        if q["risk_tier"] != p["risk_tier"]:
            bits.append(f"risk {q['risk_tier']} → {p['risk_tier']}")
        if "schedule_status" in prev.columns and pd.notna(q["schedule_status"]) \
                and q["schedule_status"] != p["schedule_status"]:
            bits.append(f"schedule {q['schedule_status']} → {p['schedule_status']}")
        if "base_completion_date" in prev.columns and pd.notna(q["base_completion_date"]) \
                and str(q["base_completion_date"]).strip() and p["base_completion_date"] is not None:
            moved = (p["base_completion_date"] - date.fromisoformat(str(q["base_completion_date"]))).days
            if moved:
                bits.append(f"finish date {'+' if moved > 0 else ''}{moved} days")
        du = p["base_unfunded_points"] - q["base_unfunded_points"]
        if pd.notna(du) and abs(du) >= 0.5:
            bits.append(f"points the money won't cover {'+' if du > 0 else ''}{du:.0f}")
        if bits:
            lines.append(f"{name}: " + "; ".join(bits) + ".")
    for pid in sorted(set(prev.index) - set(products["product_id"])):
        lines.append(f"{pid}: removed since last run.")
    header = f"Compared with last exported run (as-of {prev_asof}):"
    return [header] + (lines or ["No material changes."])


def uncounted_products(products: pd.DataFrame) -> list[str]:
    """Names of products left out of the spending totals because their spending isn't known."""
    return products.loc[products["base_weekly_burn"].isna(), "display_name"].tolist()


def key_drivers(products: pd.DataFrame) -> list[str]:
    """Plain-language drivers of current risk, derived only from computed values."""
    out = []
    for _, p in products.sort_values("tier_rank").iterrows():
        if p["risk_tier"] not in ("Critical", "Warning"):
            continue
        parts = [f"**{p['display_name']} ({p['risk_tier']}):** {p['risk_reason'].rstrip('.')}"]
        if not pd.isna(p["contractor_share_pct"]):
            parts.append(f"Contractors are {p['contractor_share_pct']:.0f}% of spending")
        if p["rolloff"]:
            n_buf = sum(1 for r in p["rolloff"] if r.get("in_buffer"))
            if len(p["rolloff"]) > n_buf:
                parts.append(f"{len(p['rolloff']) - n_buf} contractor(s) leave before the period ends")
            if n_buf:
                parts.append(f"{n_buf} contractor(s) leave inside the grace period")
        if has_flag(p["false_velocity"]):
            parts.append(f"with {p['carryover_pct']:g}% not finished and {p['rework_pct']:g}% redone, the team finishes "
                         f"{p['base_net_velocity']:.1f} points a sprint")
        out.append("; ".join(parts) + ".")
    healthy = products[products["risk_tier"] == "Healthy"]
    if len(healthy):
        surplus = healthy["base_gap_at_period_end"].clip(lower=0).sum()
        out.append(f"{len(healthy)} healthy product(s) should have {_money(surplus)} left over at period end, "
                   "which could help an at-risk product.")
    return out


def display_names(budgets: pd.DataFrame) -> dict[str, str]:
    """product_id -> the name people see: the product name, with the ID added only when two products share a name."""
    names = {pid: str(n).strip() for pid, n in zip(budgets["product_id"], budgets["product_name"])}
    seen = [n.casefold() for n in names.values()]
    return {pid: (pid if not n else f"{n} ({pid})" if seen.count(n.casefold()) > 1 else n) for pid, n in names.items()}


def run_forecast(bundle: InputBundle, cfg: ForecastConfig, output_dir: Path = DEFAULT_OUTPUT_DIR) -> ForecastResult:
    budgets, roster, metrics = bundle.budgets, bundle.roster, bundle.metrics
    member_burn = compute_member_burn(roster, metrics)
    product_ids = budgets["product_id"].tolist()
    product_burn = compute_product_burn(member_burn, product_ids)
    scen = project_scenarios(budgets, metrics, member_burn, product_burn, cfg)

    m_idx = metrics.set_index("product_id")
    pb_idx = product_burn.set_index("product_id")
    s_idx = scen.set_index(["product_id", "scenario"])
    names = display_names(budgets)
    rows = []
    for _, b in budgets.iterrows():
        pid = b["product_id"]
        met = m_idx.loc[pid] if pid in m_idx.index else None
        base, opt, slip = (s_idx.loc[(pid, s)] for s in SCENARIOS)
        has_data = bool(pb_idx.loc[pid, "burn_known"]) and not pd.isna(b["remaining_budget"])
        no_cost = missing_cost_ids(member_burn, pid)
        tier, reason = classify_cliff_risk(base["projected_depletion_date"], slip["projected_depletion_date"],
                                           b["period_end"], cfg, has_data)
        if no_cost:
            reason = (f"Hourly rate or % of time is missing for {join_names(no_cost)}, so spending isn't known and money "
                      "risk can't be assessed.")
            days_to_pe = (b["period_end"] - cfg.as_of_date).days if b["period_end"] else 0
            known = daily_burn_schedule(member_burn[member_burn["product_id"] == pid], cfg.as_of_date, max(days_to_pe, 0),
                                        1.0, cfg.honor_contract_end_dates)
            if simulate_runway(b["remaining_budget"], known) is not None:       # the missing cost can only make it worse
                reason += " The costs we do have already use up the money before the budget period ends."
        due = b["target_release_date"]
        sched, sched_reason = classify_schedule(base["projected_completion_date"], slip["projected_completion_date"],
                                                due, b["period_end"], b["deadline_type"])
        by_due, cut = points_by_due(b["remaining_backlog_points"], base["effective_net_velocity"],
                                    met["sprint_length_weeks"] if met is not None else float("nan"),
                                    cfg.as_of_date, due, base["projected_depletion_date"])
        dep, done = base["projected_depletion_date"], base["projected_completion_date"]
        p = {
            "product_id": pid,
            "product_name": b["product_name"],
            "display_name": names[pid],
            "period_start": b["period_start"],
            "period_end": b["period_end"],
            "total_annual_budget": b["total_annual_budget"],
            "remaining_budget": b["remaining_budget"],
            "remaining_backlog_points": b["remaining_backlog_points"],
            "sprint_length_weeks": met["sprint_length_weeks"] if met is not None else float("nan"),
            "avg_velocity_points": met["avg_velocity_points"] if met is not None else float("nan"),
            "carryover_pct": met["carryover_pct"] if met is not None else float("nan"),
            "rework_pct": met["rework_pct"] if met is not None else float("nan"),
            "active_blockers": met["active_blockers"] if met is not None else float("nan"),
            "last_synced_utc": met["last_synced_utc"] if met is not None else None,
            "fte_weekly_burn": pb_idx.loc[pid, "fte_weekly_burn"],
            "contractor_weekly_burn": pb_idx.loc[pid, "contractor_weekly_burn"],
            "base_weekly_burn": base["weekly_burn"],
            "base_sprint_burn": base["sprint_burn"],
            "contractor_share_pct": pb_idx.loc[pid, "contractor_share_pct"],
            "base_depletion_date": base["projected_depletion_date"],
            "optimistic_depletion_date": opt["projected_depletion_date"],
            "slip_depletion_date": slip["projected_depletion_date"],
            "base_variance_weeks": base["runway_variance_weeks"],
            "slip_variance_weeks": slip["runway_variance_weeks"],
            "base_gap_at_period_end": base["budget_gap_at_period_end"],
            "slip_gap_at_period_end": slip["budget_gap_at_period_end"],
            "base_net_velocity": base["effective_net_velocity"],
            "base_deliverable_points": base["deliverable_points"],
            "optimistic_unfunded_points": opt["unfunded_backlog_points"],
            "base_unfunded_points": base["unfunded_backlog_points"],
            "slip_unfunded_points": slip["unfunded_backlog_points"],
            "risk_tier": tier,
            "tier_rank": TIER_ORDER[tier],
            "risk_reason": reason,
            "missing_cost_ids": no_cost,
            "target_release_date": due,
            "deadline_type": b["deadline_type"],
            "base_completion_date": done,
            "optimistic_completion_date": opt["projected_completion_date"],
            "slip_completion_date": slip["projected_completion_date"],
            "base_schedule_variance_days": base["schedule_variance_days"],
            "slip_schedule_variance_days": slip["schedule_variance_days"],
            "schedule_status": sched,
            "schedule_rank": SCHEDULE_ORDER[sched],
            "schedule_reason": sched_reason,
            "points_by_due_date": by_due,
            "points_to_cut_for_due_date": cut,
            "money_runs_out_before_finish": bool(dep is not None and done is not None and dep < done),
            "false_velocity": flag_false_velocity(met, cfg),
            "context_switching": flag_context_switching(member_burn, pid, names),
            "rolloff": flag_contractor_rolloff(member_burn, pid, b["period_end"], pb_idx.loc[pid, "weekly_burn"],
                                               cfg.cliff_buffer_weeks),
        }
        p["actions"] = recommend_actions(p, cfg)
        rows.append(p)
    products = pd.DataFrame(rows)
    # Riskiest first: by tier, then by run-out date. Healthy products keep the order of the input file.
    products["_first_out"] = products["base_depletion_date"].where(products["risk_tier"] != "Healthy", None)
    products = (products.sort_values(["tier_rank", "_first_out"], na_position="last", kind="stable")
                .drop(columns="_first_out").reset_index(drop=True))
    for col in ("deadline_type", "target_release_date", "period_start"):      # keep None (pandas 3 would turn it into NaN)
        products[col] = products[col].astype(object).where(products[col].notna(), None)

    kpis = {
        "total_remaining_budget": float(products["remaining_budget"].sum(skipna=True)),
        "portfolio_weekly_burn": float(products["base_weekly_burn"].sum()),
        "portfolio_fte_weekly_burn": float(products["fte_weekly_burn"].sum()),
        "portfolio_contractor_weekly_burn": float(products["contractor_weekly_burn"].sum()),
        "products_at_cliff_risk": int(products["risk_tier"].isin(["Critical", "Warning"]).sum()),
        "products_critical": int((products["risk_tier"] == "Critical").sum()),
        "unfunded_backlog_points": float(products["base_unfunded_points"].sum(skipna=True)),
        "slip_unfunded_backlog_points": float(products["slip_unfunded_points"].sum(skipna=True)),
        "product_count": int(len(products)),
        "products_with_due_date": int((products["schedule_status"] != "No due date").sum()),
        "products_late": int((products["schedule_status"] == "Late").sum()),
        "products_schedule_at_risk": int((products["schedule_status"] == "At risk").sum()),
    }
    delta = compute_delta(products, Path(output_dir) / SNAPSHOT_FILENAME)
    return ForecastResult(cfg, products, scen, member_burn, bundle.issues,
                          check_freshness(metrics, cfg.as_of_date), kpis, delta, datetime.now(timezone.utc))


def budget_trajectories(bundle: InputBundle, result: ForecastResult, end_date: date,
                        scenarios: tuple[str, ...] = ("Base", "Slip")) -> pd.DataFrame:
    """Remaining budget per day, per product & scenario (for the runway chart). Floors at 0."""
    cfg = result.config
    horizon = max((end_date - cfg.as_of_date).days + 1, 1)
    params = scenario_parameters(cfg)
    rows = []
    for _, b in bundle.budgets.iterrows():
        pid = b["product_id"]
        members = result.member_burn[result.member_burn["product_id"] == pid]
        if members.empty or members["weekly_cost"].isna().any() or pd.isna(b["remaining_budget"]):
            continue
        for scen in scenarios:
            sched = daily_burn_schedule(members, cfg.as_of_date, horizon, params[scen]["burn_mult"],
                                        cfg.honor_contract_end_dates)
            remaining = b["remaining_budget"]
            for d in range(horizon):
                rows.append({"product_id": pid, "scenario": scen,
                             "date": cfg.as_of_date + timedelta(days=d), "remaining_budget": max(remaining, 0.0)})
                remaining -= sched[d]
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------------------
# 4. Exporters (member_id only — no personal names)
# --------------------------------------------------------------------------------------
def _share(r: dict) -> str:
    """', 38% of spending', or nothing when the product's spending isn't known."""
    return "" if pd.isna(r["share_of_burn_pct"]) else f", {r['share_of_burn_pct']:.0f}% of spending"


def _fmt_date(d) -> str:
    return d.isoformat() if isinstance(d, date) else "n/a"


def _fmt_num(x, nd=1) -> str:
    return "n/a" if x is None or pd.isna(x) else f"{x:,.{nd}f}"


def forecast_table(result: ForecastResult) -> pd.DataFrame:
    """Machine-readable forecast: one row per product x scenario."""
    p_idx = result.products.set_index("product_id")
    df = result.scenarios.copy()
    df.insert(0, "as_of_date", result.config.as_of_date.isoformat())
    df.insert(2, "product_name", df["product_id"].map(p_idx["product_name"]))
    df["period_end"] = df["product_id"].map(p_idx["period_end"]).map(_fmt_date)
    df["remaining_budget"] = df["product_id"].map(p_idx["remaining_budget"])
    df["contractor_share_pct"] = df["product_id"].map(p_idx["contractor_share_pct"])
    df["carryover_pct"] = df["product_id"].map(p_idx["carryover_pct"])
    df["rework_pct"] = df["product_id"].map(p_idx["rework_pct"])
    df["risk_tier"] = df["product_id"].map(p_idx["risk_tier"])
    df["target_release_date"] = df["product_id"].map(p_idx["target_release_date"]).map(_fmt_date)
    df["deadline_type"] = df["product_id"].map(p_idx["deadline_type"]).fillna("")
    df["schedule_status"] = df["product_id"].map(p_idx["schedule_status"])
    df["false_velocity_flag"] = df["product_id"].map(p_idx["false_velocity"].map(has_flag))
    df["context_switch_member_ids"] = df["product_id"].map(
        p_idx["context_switching"].map(lambda xs: ";".join(x["member_id"] for x in xs)))
    df["rolloff_member_ids"] = df["product_id"].map(
        p_idx["rolloff"].map(lambda xs: ";".join(f"{x['member_id']}@{x['contract_end_date']}" for x in xs)))
    df["turnover_risk_flag"] = df["rolloff_member_ids"] != ""
    df["honor_contract_end_dates"] = result.config.honor_contract_end_dates
    df["slip_cost_multiplier"] = result.config.slip_cost_multiplier
    df["cliff_buffer_weeks"] = result.config.cliff_buffer_weeks
    df["projected_depletion_date"] = df["projected_depletion_date"].map(_fmt_date)
    df["projected_completion_date"] = df["projected_completion_date"].map(_fmt_date)
    for col in ["weekly_burn", "sprint_burn", "fte_weekly_burn", "contractor_weekly_burn", "spend_to_period_end",
                "budget_gap_at_period_end", "remaining_budget"]:
        df[col] = df[col].round(2)
    for col in ["runway_days", "runway_weeks", "runway_variance_weeks", "effective_net_velocity",
                "affordable_sprints", "deliverable_points", "unfunded_backlog_points", "contractor_share_pct",
                "sprints_to_complete"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").round(2)
    return df


SCHEDULE_ICON = {"Late": "🔴", "At risk": "🟠", "On track": "🟢", "Can't estimate": "⚪"}


def _due_cell(p) -> str:
    due = p["target_release_date"]
    if due is None:
        return "—"
    kind = f" ({p['deadline_type']})" if p["deadline_type"] else ""
    return f"{_fmt_date(due)}{kind} · {SCHEDULE_ICON.get(p['schedule_status'], '')} {p['schedule_status']}"


def render_markdown_report(result: ForecastResult, bundle: InputBundle, ai_summary: str | None = None) -> str:
    """The executive brief. `ai_summary` is optional text that has already passed ai_summary.check_summary."""
    cfg, k, P = result.config, result.kpis, result.products
    synced = [t for t in P["last_synced_utc"] if t is not None]
    synced_txt = (f"{min(synced):%Y-%m-%d %H:%M} UTC" if synced and min(synced) == max(synced)
                  else f"{min(synced):%Y-%m-%d %H:%M} – {max(synced):%Y-%m-%d %H:%M} UTC" if synced else "unknown")
    tier_icon = {"Critical": "🔴 Critical", "Warning": "🟠 Warning", "Healthy": "🟢 Healthy",
                 "Insufficient Data": "⚪ Insufficient Data"}
    L = [
        "# Meskhenet AI: Runway & Turnover-Risk Brief",
        "",
        f"**As-of:** {cfg.as_of_date.isoformat()} · **Last synced:** {synced_txt} · "
        f"**Generated:** {result.generated_at_utc:%Y-%m-%d %H:%M} UTC · **Source:** {bundle.source_label.split(':')[0]}",
        "",
    ]
    if is_example_data(bundle.budgets):
        L += ["> ⚠️ **This looks like the Meskhenet AI example data, not your company's numbers.** "
              "Fill in the blank template with your own products and company name to get your real forecast.", ""]
    if result.freshness_warnings:
        L += ["> ⚠️ **Data freshness**", *[f"> - {w}" for w in result.freshness_warnings], ""]
    if ai_summary:
        L += ["## Executive Summary", "",
              "_Written by Claude from this forecast; every number and date was checked against it._", "",
              ai_summary.strip(), ""]
    L += [
        "## Executive KPIs",
        "",
        "| Money left | Spending per week | Products at risk | Work the money won't cover, in points (today's pace / if work slips) |",
        "|---|---|---|---|",
        f"| {_money(k['total_remaining_budget'])} | {_money(k['portfolio_weekly_burn'])} "
        f"(employees {_money(k['portfolio_fte_weekly_burn'])} · contractors {_money(k['portfolio_contractor_weekly_burn'])}) "
        f"| {k['products_at_cliff_risk']} of {k['product_count']} ({k['products_critical']} Critical) "
        f"| {k['unfunded_backlog_points']:.0f} / {k['slip_unfunded_backlog_points']:.0f} |",
        "",
        *([f"**Schedule:** {k['products_late']} late, {k['products_schedule_at_risk']} at risk if work slips, "
           f"{k['products_with_due_date'] - k['products_late'] - k['products_schedule_at_risk']} on track or not "
           f"estimable (of {k['products_with_due_date']} with a due date).", ""]
          if k["products_with_due_date"] else []),
        *([f"**Not counted in spending or uncovered work:** {join_names(uncounted_products(P))}. Costs are missing.", ""]
          if uncounted_products(P) else []),
        "## What Changed / Executive Delta Summary",
        "",
        *[f"- {line}" for line in result.delta_summary],
        "",
        "**Key drivers**",
        "",
        *[f"- {line}" for line in key_drivers(P)],
        "",
        "## Product Runway",
        "",
        "| Product | Money status | Spending per week | Runs out | Runs out if work slips | Weeks before (-) or after period end | Left over (-short) at period end "
        "| Contractor share | Not finished / redone | Points the money won't cover | Due · Schedule |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for _, p in P.iterrows():
        L.append(
            f"| {p['display_name']} | {tier_icon[p['risk_tier']]} | {_money(p['base_weekly_burn'])} "
            f"| {_fmt_date(p['base_depletion_date'])} | {_fmt_date(p['slip_depletion_date'])} "
            f"| {_fmt_num(p['base_variance_weeks'])} | {_money(p['base_gap_at_period_end'])} "
            f"| {_fmt_num(p['contractor_share_pct'], 0)}% | {_fmt_num(p['carryover_pct'], 0)}% / {_fmt_num(p['rework_pct'], 0)}% "
            f"| {_fmt_num(p['base_unfunded_points'], 0)} of {_fmt_num(p['remaining_backlog_points'], 0)} "
            f"| {_due_cell(p)} |"
        )
    decs = leadership_decisions(P, cfg.as_of_date)
    if decs:
        L += ["", "## Decisions Needed", "", *[f"- **{_day(d.due)}:** {decision_text(d, P)}" for d in decs]]
    L += ["", "## Product Detail & Recommended Actions", ""]
    for _, p in P.iterrows():
        L += [f"### {p['display_name']} · {tier_icon[p['risk_tier']]}", "", f"{p['risk_reason']}", ""]
        L.append(f"- **Spending:** {_money(p['base_weekly_burn'])}/wk · {_money(p['base_sprint_burn'])}/sprint "
                 f"(employees {_money(p['fte_weekly_burn'])} · contractors {_money(p['contractor_weekly_burn'])}/wk)")
        L.append(f"- **Work the money covers:** at {_fmt_num(p['base_net_velocity'])} points finished per sprint, "
                 f"{_fmt_num(p['base_deliverable_points'], 0)} of {_fmt_num(p['remaining_backlog_points'], 0)} "
                 f"points (not covered: {_fmt_num(p['optimistic_unfunded_points'], 0)} in the best case, "
                 f"{_fmt_num(p['slip_unfunded_points'], 0)} if work slips)")
        if p["target_release_date"] is not None:
            icon = SCHEDULE_ICON.get(p["schedule_status"], "")
            L.append(f"- {icon} **Schedule ({p['schedule_status']}):** {p['schedule_reason']}")
            if p["money_runs_out_before_finish"]:
                L.append(f"- 💸 **Money runs out before the work finishes:** {_fmt_date(p['base_depletion_date'])} vs. "
                         f"projected finish {_fmt_date(p['base_completion_date'])} at today's pace.")
        if has_flag(p["false_velocity"]):
            L.append(f"- ⚠️ **Velocity is higher than what actually ships:** {p['false_velocity']}")
        if p["context_switching"]:
            items = []
            for c in p["context_switching"]:
                where = ", ".join(c["other_products"]) or (f"{c['unallocated_pct']:g}% not assigned")
                items.append(f"{c['member_id']} ({c['role']}, {c['allocation_pct']:g}% here; also {where})")
            L.append("- ⚠️ **People split across products:** " + "; ".join(items))
        if p["rolloff"]:
            items = [f"{r['member_id']} ({r['role']}) ends {_day(r['contract_end_date'])}"
                     f"{' (inside the grace period)' if r.get('in_buffer') else ''}{_share(r)}"
                     for r in p["rolloff"]]
            L.append("- 🔻 **Contractors leaving (knowledge-loss risk):** " + "; ".join(items))
        L += ["", "**Recommended actions**", "", *[f"1. {a}" for a in p["actions"]], ""]
    L += ["## Model Assumptions", "", *[f"- {a}" for a in cfg.assumptions()], ""]
    if result.issues:
        L += ["## Data Issues (surfaced, not filled)", "", *[f"- {i}" for i in result.issues], ""]
    return "\n".join(L)


def write_outputs(result: ForecastResult, bundle: InputBundle, output_dir: Path = DEFAULT_OUTPUT_DIR,
                  ai_summary: str | None = None) -> dict[str, Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    report = output_dir / REPORT_FILENAME
    table = output_dir / FORECAST_FILENAME
    report.write_text(render_markdown_report(result, bundle, ai_summary), encoding="utf-8")
    forecast_table(result).to_csv(table, index=False)
    write_snapshot(result, output_dir)
    return {"report": report, "forecast": table}


def write_snapshot(result: ForecastResult, output_dir: Path) -> Path:
    """Baseline for the next run's delta summary."""
    cols = ["product_id", "remaining_budget", "base_weekly_burn", "base_depletion_date", "risk_tier", "base_unfunded_points",
            "base_completion_date", "schedule_status"]
    snap = result.products[cols].copy()
    for col in ("base_depletion_date", "base_completion_date"):
        snap[col] = snap[col].map(_fmt_date).replace("n/a", "")
    snap.insert(0, "as_of_date", result.config.as_of_date.isoformat())
    path = Path(output_dir) / SNAPSHOT_FILENAME
    snap.to_csv(path, index=False)
    return path


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Meskhenet AI budget runway & turnover-risk forecaster")
    ap.add_argument("--as-of-date", type=date.fromisoformat, default=date.today(),
                    help="YYYY-MM-DD (default: today)")
    ap.add_argument("--cliff-buffer-weeks", type=float, default=2.0)
    ap.add_argument("--slip-multiplier", type=float, default=1.20, help="Slip-case weekly burn multiplier")
    ap.add_argument("--honor-contract-end-dates", action="store_true",
                    help="Stop contractor burn after contract_end_date")
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR,
                    help="Folder with one .xlsx workbook or the three CSVs, or the .xlsx file itself")
    ap.add_argument("--output-dir", type=Path, default=None,
                    help="Default: output/ for the sample data, otherwise <client folder>/output")
    args = ap.parse_args(argv)
    output_dir = args.output_dir or default_output_dir(args.data_dir)

    cfg = ForecastConfig(as_of_date=args.as_of_date, cliff_buffer_weeks=args.cliff_buffer_weeks,
                         slip_cost_multiplier=args.slip_multiplier,
                         honor_contract_end_dates=args.honor_contract_end_dates)
    try:
        bundle = load_all(resolve_source(args.data_dir), cfg)
    except InputSourceError as exc:
        print(f"INPUT ERROR: {exc}", file=sys.stderr)
        return 2
    result = run_forecast(bundle, cfg, output_dir)
    paths = write_outputs(result, bundle, output_dir)

    for w in result.freshness_warnings:
        print(f"FRESHNESS: {w}")
    for i in result.issues:
        print(f"DATA ISSUE: {i}")
    for _, p in result.products.iterrows():
        print(f"{p['product_id']:<11} {p['risk_tier']:<9} base {_fmt_date(p['base_depletion_date'])}  "
              f"slip {_fmt_date(p['slip_depletion_date'])}  burn {_money(p['base_weekly_burn'])}/wk")
    print(f"Wrote {paths['report']} and {paths['forecast']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
