"""The input workbook: the blank template clients fill in, and a filled-in example.

Both come from one builder, and the tab names and headers come from forecast_engine, so they always match
what the loader reads:
    blank_template()            -> bytes   Settings, Products, Team, Sprints and an optional Advanced tab
    example_workbook(today)     -> bytes   the same, filled in with the demo's Sample Business data

The example's dates are the demo's, moved so its forecast date is `today`. Only the gaps between dates matter to
the forecast, so it always shows one Critical / Late product, one Warning / At-risk product and two Healthy ones.
An upload whose company name is still "Sample Business" is recognized as the example: the brief says so, and on a
free trial it doesn't use up an upload.
"""

from __future__ import annotations

import csv
import io
from datetime import date

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import forecast_engine as fe

LAST_ROW = 500          # dropdowns, checks and date formats cover rows 2..LAST_ROW
DATE_FORMAT = "yyyy-mm-dd"
H = fe.TEMPLATE_HEADERS
ADVANCED = fe.TEMPLATE_ADVANCED

HINTS = {
    "Products": {
        "product_name": "One row per product. Use any name you like; the other tabs pick from this list.",
        "total_annual_budget": "The full budget for the year.",
        "remaining_budget": "What's left on the date in Settings.",
        "remaining_backlog_points": "Points still to deliver, in the same scale the team uses for its sprints.",
        "target_release_date": "When the work is due, e.g. 2027-03-31. Leave blank if there's no date.",
    },
    "Team": {
        "name": "Any label, e.g. Dev 1. No real names needed. Same label = same person.",
        "role": "e.g. Backend Engineer, QA Engineer, Product Owner.",
        "employment_type": "Choose Employee or Contractor.",
        "product_name": "Choose from your Products tab.",
        "allocation_pct": "Share of this person's time on this product. Type 50 for 50%.",
        "blended_hourly_rate": "Loaded hourly cost for employees, bill rate for contractors. Averages by role are fine.",
        "contract_end_date": "Contractors only, e.g. 2027-03-12.",
    },
    "Sprints": {
        "product_name": "Choose from your Products tab.",
        "avg_velocity_points": "Average points planned at the START of a sprint, not points completed. "
                               "Jira: Commitment. Azure DevOps: Planned.",
        "carryover_pct": "Share of planned points not finished by the end of the sprint. Type 32 for 32%.",
        "rework_pct": "Share of finished points spent fixing or redoing work already marked done. Type 18 for 18%.",
    },
    ADVANCED: {
        "product_name": "Choose from your Products tab.",
        "deadline_type": "Hard = a contract, regulatory or customer promise. Soft = an internal target.",
        "active_blockers": "Items blocked right now.",
        "avg_throughput_items": "Average number of items finished per sprint.",
        "period_start": "First day of the budget period, e.g. 2027-01-01.",
        "target_release_note": "The release this budget pays for.",
    },
}
SETTING_HELP = {
    "company": "Your company's name.",
    "as_of": "The day your numbers are from. Pull every number as of this date.",
    "period_end": "Last day of the budget period, e.g. 2027-03-31.",
    "weekly_hours": "Usually 40. Applies to everyone.",
    "sprint_length_weeks": "Usually 2. Applies to every team.",
}
HOW_TO = [
    "How to fill this in",
    "1. Answer the five settings above.",
    "2. Products: one row per product.",
    "3. Team: one row per person per product. Someone split 50/50 gets two rows with the same label.",
    "4. Sprints: one row per product, averages from your last 3 to 6 sprints.",
    "5. Save the file and upload it. Anything missing is listed in plain words, never guessed.",
    "The Advanced tab is optional. Hover over a column header for a short hint.",
]
DATE_COLS = {"target_release_date", "contract_end_date", "period_start"}
PCT_COLS = {"allocation_pct", "carryover_pct", "rework_pct"}
NUMBER_COLS = {"total_annual_budget", "remaining_budget", "remaining_backlog_points", "blended_hourly_rate",
               "avg_velocity_points", "active_blockers", "avg_throughput_items"}
MONEY_COLS = {"total_annual_budget", "remaining_budget"}

HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="F1EEE6")
INPUT_FILL = PatternFill("solid", fgColor="FFFBEB")
HELP_FONT = Font(color="5A6270")
LINE = Border(bottom=Side(style="thin", color="D6D2C6"))


# --------------------------------------------------------------------------------------
# Example data: the demo's, with every date moved by the same number of days
# --------------------------------------------------------------------------------------
def example_tables(today: date) -> dict[str, list[list]]:
    def rows(name: str) -> list[dict]:
        with open(fe.DEFAULT_DATA_DIR / name, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    budgets, roster, metrics = (rows(fe.CsvSource.FILES[k]) for k in ("budgets", "roster", "delivery_metrics"))
    shift = today - date.fromisoformat(metrics[0]["last_synced_utc"][:10])
    moved = lambda text: date.fromisoformat(text) + shift if text else None       # noqa: E731
    name = {b["product_id"]: b["product_name"] for b in budgets}
    num = lambda x: float(x) if "." in x else int(x)                              # noqa: E731
    return {
        "Settings": [fe.EXAMPLE_COMPANY, today, moved(budgets[0]["period_end"]), num(roster[0]["weekly_hours"]),
                     num(metrics[0]["sprint_length_weeks"])],
        "Products": [[b["product_name"], num(b["total_annual_budget"]), num(b["remaining_budget"]),
                      num(b["remaining_backlog_points"]), moved(b["target_release_date"])] for b in budgets],
        "Team": [[r["name"], r["role"], "Contractor" if r["employment_type"] == "Contractor" else "Employee",
                  name[r["product_id"]], num(r["allocation_pct"]), num(r["blended_hourly_rate"]),
                  moved(r["contract_end_date"])] for r in roster],
        "Sprints": [[name[m["product_id"]], num(m["avg_velocity_points"]), num(m["carryover_pct"]), num(m["rework_pct"])]
                    for m in metrics],
        ADVANCED: [[name[m["product_id"]], None, num(m["active_blockers"]), num(m["avg_throughput_items"]), None, None]
                   for m in metrics],
    }


# --------------------------------------------------------------------------------------
# Builder
# --------------------------------------------------------------------------------------
def _check(ws, cells: str, column: str) -> None:
    """Dropdowns and simple checks for one column (or one Settings cell)."""
    if column == "employment_type":
        dv = DataValidation(type="list", formula1='"Employee,Contractor"', allow_blank=True)
        dv.error, dv.errorTitle = "Choose Employee or Contractor.", "Employee or contractor"
    elif column == "deadline_type":
        dv = DataValidation(type="list", formula1='"Hard,Soft"', allow_blank=True)
        dv.error, dv.errorTitle = "Choose Hard or Soft, or leave it blank.", "Deadline type"
    elif column == "product_name" and ws.title != "Products":
        dv = DataValidation(type="list", formula1=f"Products!$A$2:$A${LAST_ROW}", allow_blank=True)
        dv.error, dv.errorTitle = "Choose a product from your Products tab. Add it there first.", "Product"
    elif column in PCT_COLS:
        dv = DataValidation(type="decimal", operator="between", formula1="0", formula2="100", allow_blank=True)
        dv.error, dv.errorTitle = "Enter a number from 0 to 100, e.g. 32 for 32%.", "Percentage"
        dv.prompt, dv.promptTitle, dv.showInputMessage = "Type 32 for 32% (no % sign).", "Percentage", True
    elif column in NUMBER_COLS or column in ("weekly_hours", "sprint_length_weeks"):
        dv = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
        dv.error, dv.errorTitle = "Enter a number of 0 or more.", "Number"
    elif column in DATE_COLS or column in ("as_of", "period_end"):
        dv = DataValidation(type="date", operator="greaterThan", formula1="36526", allow_blank=True)     # after 2000-01-01
        dv.error, dv.errorTitle = "Enter a date, e.g. 2027-03-31.", "Date"
    else:
        return
    dv.showErrorMessage = True
    ws.add_data_validation(dv)
    dv.add(cells)


def _settings_sheet(ws, answers: list) -> None:
    for i, text in enumerate(("Setting", "Your answer", "What to enter"), start=1):
        c = ws.cell(row=1, column=i, value=text)
        c.font, c.fill = HEADER_FONT, HEADER_FILL
    for r, ((key, label), answer) in enumerate(zip(fe.TEMPLATE_SETTINGS.items(), answers), start=2):
        ws.cell(row=r, column=1, value=label).border = LINE
        c = ws.cell(row=r, column=2, value=answer)
        c.fill, c.border, c.alignment = INPUT_FILL, LINE, Alignment(horizontal="left")
        if key in ("as_of", "period_end"):
            c.number_format = DATE_FORMAT
        _check(ws, f"B{r}", key)
        h = ws.cell(row=r, column=3, value=SETTING_HELP[key])
        h.font, h.border = HELP_FONT, LINE
    for r, text in enumerate(HOW_TO, start=9):
        ws.cell(row=r, column=1, value=text).font = HEADER_FONT if r == 9 else HELP_FONT
    for letter, width in (("A", 26), ("B", 24), ("C", 62)):
        ws.column_dimensions[letter].width = width


def _table_sheet(ws, tab: str, rows: list[list]) -> None:
    ws.freeze_panes = "B2"
    for i, (column, header) in enumerate(H[tab].items(), start=1):
        letter = get_column_letter(i)
        c = ws.cell(row=1, column=i, value=header)
        c.font, c.fill = HEADER_FONT, HEADER_FILL
        note = Comment(HINTS[tab][column], "Meskhenet AI")
        note.width, note.height = 280, 90
        c.comment = note
        ws.column_dimensions[letter].width = max(len(header) + 4, 18)
        _check(ws, f"{letter}2:{letter}{LAST_ROW}", column)
        fmt = DATE_FORMAT if column in DATE_COLS else "#,##0" if column in MONEY_COLS else None
        if fmt:
            for r in range(2, max(60, len(rows) + 2)):
                ws.cell(row=r, column=i).number_format = fmt
            ws.column_dimensions[letter].number_format = fmt
    for r, values in enumerate(rows, start=2):
        for i, v in enumerate(values, start=1):
            if v is not None:
                ws.cell(row=r, column=i, value=v)


def build(fill: dict[str, list] | None = None) -> bytes:
    """The workbook as bytes; `fill` is example_tables() output, or None for the blank template."""
    fill = fill or {}
    d = fe.ForecastConfig()
    wb = Workbook()
    ws = wb.active
    ws.title = "Settings"
    _settings_sheet(ws, fill.get("Settings", [None, None, None, int(d.default_weekly_hours), int(d.default_sprint_length_weeks)]))
    for tab in ("Products", "Team", "Sprints", ADVANCED):
        sheet = wb.create_sheet(tab)
        _table_sheet(sheet, tab, fill.get(tab, []))
        if tab == ADVANCED:
            sheet.sheet_properties.tabColor = "A6A6A6"
    wb.properties.creator = "Meskhenet AI"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def blank_template() -> bytes:
    return build()


def example_workbook(today: date | None = None) -> bytes:
    return build(example_tables(today or date.today()))


EXAMPLE_FILENAME = "meskhenet_example.xlsx"
