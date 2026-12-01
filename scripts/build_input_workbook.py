"""Build templates/sprintrunway_inputs.xlsx, the one-workbook input template.

Run from the project folder:
    python scripts/build_input_workbook.py

Column lists come from src/forecast_engine.py, so the template always matches what the engine reads.
"""

from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import forecast_engine as fe  # noqa: E402

OUT = ROOT / "templates" / "sprintrunway_inputs.xlsx"
GUIDE_URL = "https://github.com/jmfaust76/sprint-runway-mvp/blob/main/templates/FILL_IN_GUIDE.md"
LAST_ROW = 1000  # validation and formats cover rows 2..LAST_ROW

TABLES = {
    "budgets": fe.BUDGET_COLUMNS + ["target_release_note"],
    "roster_allocations": fe.ROSTER_COLUMNS,
    "delivery_metrics": fe.METRICS_COLUMNS,
}
DATE_COLS = {"period_start", "period_end", "contract_end_date"}
PCT_COLS = {"allocation_pct", "carryover_pct", "rework_pct"}
TEXT_COLS = {"product_id", "member_id", "last_synced_utc"}
NON_NEGATIVE_COLS = {
    "total_annual_budget", "remaining_budget", "remaining_backlog_points", "blended_hourly_rate",
    "weekly_hours", "sprint_length_weeks", "avg_velocity_points", "avg_throughput_items", "active_blockers",
}
HINTS = {
    "product_id": "Short ID you choose, e.g. PROD-ALPHA. Use the exact same ID on every tab.",
    "remaining_budget": "Money left on your as-of date.",
    "remaining_backlog_points": "Points still to deliver this period, in the team's velocity scale.",
    "target_release_note": "Optional.",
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
    ("SprintRunway diagnostic: input workbook", True),
    ("", False),
    ("1. Fill in the three tabs: budgets, roster_allocations and delivery_metrics.", False),
    ("2. Keep the header rows exactly as they are. Extra columns are ignored.", False),
    ("3. Pick one as-of date (e.g. today) and pull every number as of that date. Tell us the date.", False),
    ("4. budgets and delivery_metrics: one row per product. roster_allocations: one row per person per "
     "product (a 50/50 split is two rows with the same member_id).", False),
    ("5. Use the same product_id on every tab.", False),
    ("6. Percentages: type plain numbers, e.g. 32 for 32%. Don't type the % sign.", False),
    ("7. Dates: YYYY-MM-DD, e.g. 2026-12-18.", False),
    ("8. Velocity means points COMMITTED at sprint start, not points completed.", False),
    ("9. No real names needed: put a label like 'Contractor Dev 1' in the name column.", False),
    ("10. Send back this one file. You can rename it.", False),
    ("", False),
    ("Hover over a column header for a short hint. Full column-by-column guide:", False),
    (GUIDE_URL, False),
]

HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="DCE6F2")


def _add_validation(ws, col_letter: str, column: str) -> None:
    cells = f"{col_letter}2:{col_letter}{LAST_ROW}"
    if column == "employment_type":
        dv = DataValidation(type="list", formula1='"FTE,Contractor,Vendor"', allow_blank=True)
        dv.error, dv.errorTitle = "Choose FTE, Contractor or Vendor.", "Employment type"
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


def build(path: Path = OUT) -> Path:
    wb = Workbook()
    info = wb.active
    info.title = "Instructions"
    for row, (text, bold) in enumerate(INSTRUCTIONS, start=1):
        cell = info.cell(row=row, column=1, value=text)
        cell.font = Font(bold=bold, size=14 if bold else 11)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    info.column_dimensions["A"].width = 110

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

    wb.properties.creator = "SprintRunway AI"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    print(f"Wrote {build().relative_to(ROOT)}")
