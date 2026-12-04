"""The input workbook: the blank template clients fill in, and a filled-in example.

Both come from one builder so they always match what the engine reads:
    blank_template()            -> bytes   Instructions + locked Example tab + three empty tabs
    example_workbook(today)     -> bytes   the same, with the example data in the three real tabs

The example company uses product IDs starting with "EX-" (fe.EXAMPLE_ID_PREFIX), so an upload of it is
recognised: the brief says it's example data, and on a free trial it doesn't use up an upload.
Its dates are set relative to `today`, so the example always shows one Critical / Late product, one
Warning / At-risk product and one Healthy / On-track product, whenever it's downloaded.
"""

from __future__ import annotations

import calendar
import io
import math
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import forecast_engine as fe

LAST_ROW = 1000  # validation and formats cover rows 2..LAST_ROW

TABLES = {
    "budgets": fe.BUDGET_COLUMNS + fe.OPTIONAL_BUDGET_COLUMNS,
    "roster_allocations": fe.ROSTER_COLUMNS,
    "delivery_metrics": fe.METRICS_COLUMNS,
}
DATE_COLS = {"period_start", "period_end", "contract_end_date", "target_release_date"}
PCT_COLS = {"allocation_pct", "carryover_pct", "rework_pct"}
TEXT_COLS = {"product_id", "member_id", "last_synced_utc"}
NON_NEGATIVE_COLS = {
    "total_annual_budget", "remaining_budget", "remaining_backlog_points", "blended_hourly_rate",
    "weekly_hours", "sprint_length_weeks", "avg_velocity_points", "avg_throughput_items", "active_blockers",
}
HINTS = {
    "product_id": "Short ID you choose, e.g. PROD-ALPHA. Use the exact same ID on every tab.",
    "remaining_budget": "Money left on your as-of date.",
    "remaining_backlog_points": "Points still to deliver, in the team's velocity scale.",
    "target_release_note": "Optional. The release this budget must land, e.g. 'Q1 Enrollment Release'.",
    "target_release_date": "Optional. When the work is due, e.g. 2027-02-15. Leave blank if there's no date.",
    "deadline_type": "Optional. Hard = contract, regulatory or customer commitment. Soft = internal target.",
    "member_id": "Any stable ID, e.g. EMP-01. The only identifier used in reports.",
    "name": "Any label is fine, e.g. 'Contractor Dev 1'. Real names aren't needed.",
    "employment_type": "FTE, Contractor or Vendor.",
    "allocation_pct": "Share of this person's time on this product: 0-100. Type 50 for 50%.",
    "blended_hourly_rate": "Loaded hourly cost (FTE) or bill rate (contractor). Role-band averages are fine.",
    "weekly_hours": "Usually 40. Leave blank to use 40.",
    "contract_end_date": "Required for contractors and vendors. Leave blank for FTEs.",
    "sprint_length_weeks": "e.g. 2. Leave blank to use 2.",
    "avg_velocity_points": "Average points COMMITTED at sprint start (Jira: Commitment; Azure DevOps: Planned).",
    "carryover_pct": "(committed - completed) / committed x 100. Type 32 for 32%.",
    "rework_pct": "Share of completed points spent redoing done work. Type 18 for 18%.",
    "active_blockers": "Items blocked or impeded right now.",
    "last_synced_utc": "When you pulled these numbers, e.g. 2026-11-21T15:00:00Z.",
}
INSTRUCTIONS = [
    ("SprintRunway: input workbook", True),
    ("", False),
    ("See the 'Example' tab for a filled-in workbook you can copy. It's locked so you can't type over it by accident.", False),
    ("", False),
    ("1. Fill in the three tabs: budgets, roster_allocations and delivery_metrics.", False),
    ("2. Keep the header rows exactly as they are. Extra columns are ignored.", False),
    ("3. Pull every number as of one date, ideally today.", False),
    ("4. budgets and delivery_metrics: one row per product. roster_allocations: one row per person per "
     "product (a 50/50 split is two rows with the same member_id).", False),
    ("5. Use the same product_id on every tab.", False),
    ("6. Percentages: type plain numbers, e.g. 32 for 32%. Don't type the % sign.", False),
    ("7. Dates: YYYY-MM-DD, e.g. 2026-12-18.", False),
    ("8. Velocity means points COMMITTED at sprint start, not points completed.", False),
    ("9. Optional: target_release_date (when the work is due) and deadline_type (Hard or Soft) let SprintRunway "
     "tell you whether each product will finish on time.", False),
    ("10. No real names needed: put a label like 'Contractor Dev 1' in the name column.", False),
    ("11. Save the file and upload it on your SprintRunway page. Your brief appears in about a minute.", False),
    ("", False),
    ("Hover over a column header for a short hint. Blank or unreadable cells are listed in your brief, never guessed.", False),
]

HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="DCE6F2")
EXAMPLE_FILL = PatternFill("solid", fgColor="F2F2F2")
NOTE_FONT = Font(italic=True, color="555555")


# --------------------------------------------------------------------------------------
# Example data (dates relative to `today`)
# --------------------------------------------------------------------------------------
def _month_end(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def example_tables(today: date) -> dict[str, list[list]]:
    """Rows for the three tabs, plus a note per row (last item), for the example company."""
    pe = _month_end(today + timedelta(days=70))                 # budget period end, 10-14 weeks out
    weeks_pe = (pe - today).days / 7
    sprints_to = lambda d: (d - today).days / 14               # noqa: E731  (2-week sprints)
    nv = lambda v, c, r: v * (1 - c / 100) * (1 - r / 100)      # noqa: E731

    burn = {"EX-PORTAL": 120 * 40 + 140 * 40 + 0.5 * 100 * 40,  # matches the roster below
            "EX-BILLING": 115 * 40 + 95 * 40,
            "EX-REPORTS": 0.5 * 100 * 40 + 110 * 40}
    remaining = {"EX-PORTAL": round(burn["EX-PORTAL"] * weeks_pe * 0.80, -3),     # Critical
                 "EX-BILLING": round(burn["EX-BILLING"] * weeks_pe * 1.12, -3),   # Warning
                 "EX-REPORTS": round(burn["EX-REPORTS"] * weeks_pe * 1.60, -3)}   # Healthy
    due = {"EX-PORTAL": pe, "EX-BILLING": pe + timedelta(days=14), "EX-REPORTS": pe + timedelta(days=42)}
    metrics = {"EX-PORTAL": (36, 28, 15), "EX-BILLING": (30, 24, 12), "EX-REPORTS": (24, 10, 5)}
    backlog = {  # Late by ~30%; on time by ~5% but late if work slips; comfortably on time
        "EX-PORTAL": math.ceil(nv(*metrics["EX-PORTAL"]) * sprints_to(due["EX-PORTAL"]) * 1.30),
        "EX-BILLING": math.floor(nv(*metrics["EX-BILLING"]) * sprints_to(due["EX-BILLING"]) * 0.955),
        "EX-REPORTS": math.floor(nv(*metrics["EX-REPORTS"]) * sprints_to(due["EX-REPORTS"]) * 0.70),
    }
    start = pe - timedelta(days=364)
    synced = f"{today.isoformat()}T15:00:00Z"
    names = {"EX-PORTAL": "Customer Portal", "EX-BILLING": "Billing Service", "EX-REPORTS": "Reporting"}
    notes = {"EX-PORTAL": "Hard deadline: promised to a customer.",
             "EX-BILLING": "Soft deadline: an internal target.",
             "EX-REPORTS": "target_release_note is optional free text."}
    releases = {"EX-PORTAL": "Self-service sign-up", "EX-BILLING": "Invoice automation", "EX-REPORTS": "Exec dashboards"}
    kinds = {"EX-PORTAL": "Hard", "EX-BILLING": "Soft", "EX-REPORTS": "Soft"}
    budgets = [[pid, names[pid], start, pe, remaining[pid] * 4, remaining[pid], backlog[pid], releases[pid],
                due[pid], kinds[pid], notes[pid]] for pid in names]
    roster = [
        ["EX-01", "FTE Engineer 1", "Tech Lead", "FTE", "EX-PORTAL", 100, 120, 40, None,
         "FTEs: leave contract_end_date blank."],
        ["EX-02", "Contractor Dev 1", "Full-Stack Engineer", "Contractor", "EX-PORTAL", 100, 140, 40,
         today + timedelta(days=28), "Contractors need a contract_end_date."],
        ["EX-03", "FTE Product Owner 1", "Product Owner", "FTE", "EX-PORTAL", 50, 100, 40, None,
         "50/50 split = two rows with the same member_id ..."],
        ["EX-03", "FTE Product Owner 1", "Product Owner", "FTE", "EX-REPORTS", 50, 100, 40, None,
         "... one row per product."],
        ["EX-04", "FTE Engineer 2", "Backend Engineer", "FTE", "EX-BILLING", 100, 115, 40, None,
         "Rates: role-band averages are fine."],
        ["EX-05", "Contractor QA 1", "QA Engineer", "Contractor", "EX-BILLING", 100, 95, 40,
         pe + timedelta(days=120), "Name column: any label, no real names."],
        ["EX-06", "FTE Engineer 3", "Data Engineer", "FTE", "EX-REPORTS", 100, 110, 40, None, ""],
    ]
    metric_rows = []
    m_notes = {"EX-PORTAL": "Velocity = points COMMITTED at sprint start. 28 means 28% (no % sign).",
               "EX-BILLING": "Same last 3-6 sprints for every number in a row.",
               "EX-REPORTS": "active_blockers: how many items are blocked right now."}
    throughput = {"EX-PORTAL": 12, "EX-BILLING": 10, "EX-REPORTS": 9}
    blockers = {"EX-PORTAL": 2, "EX-BILLING": 1, "EX-REPORTS": 0}
    for pid, (v, c, r) in metrics.items():
        metric_rows.append([pid, 2, v, throughput[pid], c, r, blockers[pid], synced, m_notes[pid]])
    return {"budgets": budgets, "roster_allocations": roster, "delivery_metrics": metric_rows}


# --------------------------------------------------------------------------------------
# Builder
# --------------------------------------------------------------------------------------
def _add_validation(ws, col_letter: str, column: str) -> None:
    cells = f"{col_letter}2:{col_letter}{LAST_ROW}"
    if column == "employment_type":
        dv = DataValidation(type="list", formula1='"FTE,Contractor,Vendor"', allow_blank=True)
        dv.error, dv.errorTitle = "Choose FTE, Contractor or Vendor.", "Employment type"
    elif column == "deadline_type":
        dv = DataValidation(type="list", formula1='"Hard,Soft"', allow_blank=True)
        dv.error, dv.errorTitle = "Choose Hard or Soft, or leave it blank.", "Deadline type"
    elif column in PCT_COLS:
        dv = DataValidation(type="decimal", operator="between", formula1="0", formula2="100", allow_blank=True)
        dv.error, dv.errorTitle = "Enter a number from 0 to 100, e.g. 32 for 32%.", "Percentage"
        dv.prompt, dv.promptTitle = "Type 32 for 32% (no % sign).", "Percentage"
        dv.showInputMessage = True
    elif column in NON_NEGATIVE_COLS:
        dv = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
        dv.error, dv.errorTitle = "Enter a number of 0 or more.", "Number"
    else:
        return
    dv.showErrorMessage = True
    ws.add_data_validation(dv)
    dv.add(cells)


def _example_sheet(wb: Workbook, tables: dict[str, list[list]]) -> None:
    ws = wb.create_sheet("Example")
    ws.sheet_properties.tabColor = "A6A6A6"
    ws["A1"] = "Example: a filled-in workbook. Look, don't type here."
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = ("A made-up company with 3 products and 6 people. Copy the pattern into the three tabs to the right; "
                "this tab is ignored when you upload.")
    row = 4
    widths: dict[int, int] = {}
    for sheet, columns in TABLES.items():
        ws.cell(row=row, column=1, value=f"Tab: {sheet}").font = Font(bold=True, size=12)
        row += 1
        for idx, column in enumerate(columns + ["note"], start=1):
            c = ws.cell(row=row, column=idx, value=column)
            c.font, c.fill = HEADER_FONT, HEADER_FILL
            widths[idx] = max(widths.get(idx, 0), len(column) + 4)
        row += 1
        for values in tables[sheet]:
            for idx, v in enumerate(values, start=1):
                c = ws.cell(row=row, column=idx, value=v)
                c.fill = EXAMPLE_FILL
                if isinstance(v, date):
                    c.number_format = "yyyy-mm-dd"
                if idx == len(values):
                    c.font = NOTE_FONT
                widths[idx] = max(widths.get(idx, 0), min(len(str(v)) + 2, 60) if v is not None else 0)
            row += 1
        row += 1
    for idx, w in widths.items():
        ws.column_dimensions[get_column_letter(idx)].width = max(w, 12)
    ws.protection.sheet = True               # read and copy, no typing over it


def build(fill: dict[str, list[list]] | None = None, today: date | None = None) -> bytes:
    """The workbook as bytes. `fill` puts rows (without their note) into the three real tabs."""
    today = today or date.today()
    wb = Workbook()
    info = wb.active
    info.title = "Instructions"
    for r, (text, bold) in enumerate(INSTRUCTIONS, start=1):
        cell = info.cell(row=r, column=1, value=text)
        cell.font = Font(bold=bold, size=14 if bold else 11)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    info.column_dimensions["A"].width = 110
    _example_sheet(wb, example_tables(today))

    for sheet, columns in TABLES.items():
        ws = wb.create_sheet(sheet)
        ws.freeze_panes = "A2"
        for idx, column in enumerate(columns, start=1):
            letter = get_column_letter(idx)
            cell = ws.cell(row=1, column=idx, value=column)
            cell.font, cell.fill = HEADER_FONT, HEADER_FILL
            if column in HINTS:
                cell.comment = Comment(HINTS[column], "SprintRunway")
            dim = ws.column_dimensions[letter]
            dim.width = max(len(column) + 4, 14)
            if column in DATE_COLS:
                dim.number_format = "yyyy-mm-dd"
            elif column in TEXT_COLS:
                dim.number_format = "@"
            _add_validation(ws, letter, column)
        for values in (fill or {}).get(sheet, []):
            ws.append(values[: len(columns)])
            for c in ws[ws.max_row]:
                if isinstance(c.value, date):
                    c.number_format = "yyyy-mm-dd"

    wb.properties.creator = "SprintRunway AI"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def blank_template(today: date | None = None) -> bytes:
    return build(None, today)


def example_workbook(today: date | None = None) -> bytes:
    today = today or date.today()
    return build(example_tables(today), today)


EXAMPLE_FILENAME = "sprintrunway_example.xlsx"
