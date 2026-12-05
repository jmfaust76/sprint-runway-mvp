# Meskhenet AI: Fill-In Guide

Fill in **three small tables**: budgets, team allocations and delivery metrics. Upload the file on your Meskhenet AI page, and **within about a minute** you get:
- a leadership view: which products may run out of money, which will miss their due date, and the decisions needed, with dates;
- a runway & risk brief you can download;
- a forecast table (CSV); and
- a plain-English summary.

You don't need timesheets, Jira access or real names. Expect about an hour the first time. Most of it is pulling four numbers per team from your sprint reports.

**Start here:**
1. On your Meskhenet AI page, click **Blank template** (under Upload spreadsheet).
2. Open the **Example** tab to see a filled-in workbook. It's locked, so you can read and copy it but not type over it.
3. Want to see the result first? Click **Filled-in example** and upload it as-is. On a free trial, uploading the example doesn't use up one of your uploads.

**Pick one as-of date**, ideally today, and pull every number as of that date.

---

## 1. `budgets`: one row per product or squad budget

| Column | What to enter |
|---|---|
| `product_id` | A short ID you choose, e.g. `PROD-ALPHA`. Use the **exact same ID** in the other two tables. |
| `product_name` | Plain name, e.g. `Member Portal` |
| `period_start`, `period_end` | The budget period, e.g. `2026-01-01` and `2026-12-31` |
| `total_annual_budget` | The full budget for the period |
| `remaining_budget` | What's left **on your as-of date** |
| `remaining_backlog_points` | Points still to deliver, in the same point scale the team uses for velocity |
| `target_release_note` | *Optional.* The release this budget must land, e.g. `Q4 Enrollment Release` |
| `target_release_date` | *Optional.* When the work is **due**, e.g. `2027-02-15`. With it, Meskhenet AI tells you whether each product finishes on time. |
| `deadline_type` | *Optional.* `Hard` for a contract, regulatory or customer commitment. `Soft` for an internal target that could move. |

## 2. `roster_allocations`: one row per person, per product

If someone splits time across products, give them **one row per product with the same `member_id`**. For example, a 50/50 split is two rows at `50`.

| Column | What to enter |
|---|---|
| `member_id` | Any stable ID, e.g. `EMP-01`. It's the only identifier that appears in reports. |
| `name` | **Any label.** Real names aren't needed. `Contractor Dev 1` or `FTE QA 2` works fine. |
| `role` | e.g. `Senior Backend Eng`, `QA Engineer`, `Product Owner` |
| `employment_type` | `FTE` or `Contractor` (`Vendor` is also accepted) |
| `product_id` | Must match a row in `budgets` |
| `allocation_pct` | Share of this person's time on this product, `0`–`100`. One person's rows shouldn't add up to more than 100. |
| `blended_hourly_rate` | Hourly cost. For FTEs, a loaded cost (salary + benefits + overhead ÷ hours). For contractors, the bill rate. **Averages by role band are fine.** |
| `weekly_hours` | Usually `40`. Leave blank to use 40. |
| `contract_end_date` | **Required for contractors and vendors.** Leave blank for FTEs. |

## 3. `delivery_metrics`: one row per product

Use the **same last 3–6 completed sprints** for every number in a row.

| Column | What to enter | Where to find it |
|---|---|---|
| `sprint_length_weeks` | e.g. `2` (blank = 2) | Your sprint settings |
| `avg_velocity_points` | **Average points committed at sprint start.** This is the planned amount, *not* the completed amount. | Jira Velocity Chart: the **Commitment** bar · Azure DevOps Velocity widget: **Planned** |
| `carryover_pct` | Share of committed points **not finished** by sprint end: `(committed − completed) ÷ committed × 100`. If completed is more than committed, enter `0`. | Same chart: Commitment vs. Completed (Azure DevOps: Planned vs. Completed) |
| `rework_pct` | Share of completed points spent **fixing or redoing work already marked done**: bugs against shipped stories, reopened items. If bugs aren't pointed, use item counts instead. | A filter on bug and reopened issues within those sprints |
| `avg_throughput_items` | Average number of items completed per sprint, of any type | Sprint reports or a Done-items filter |
| `active_blockers` | How many items are blocked or impeded **right now** | Board filter for flagged or blocked items |
| `last_synced_utc` | When you pulled these numbers, e.g. `2026-11-21T15:00:00Z` | — |

> **Why committed, not completed?** We subtract carryover from velocity ourselves. If you enter completed points, unfinished work gets subtracted twice, and your runway and finish dates look worse than they are.

---

## How the due date is used

For each product, Meskhenet AI estimates when the remaining backlog will be done at today's pace (velocity after carryover and rework), and again if work slips:
- 🟢 **On track**: finishes by the due date, even if work slips.
- 🟠 **At risk**: on time at today's pace, late if work slips.
- 🔴 **Late**: late even at today's pace. The brief says by how many weeks and roughly how many points to cut to make the date.

This is separate from the money risk (Critical / Warning / Healthy). It also flags when **the money runs out before the work finishes**.

## Formatting rules (these prevent most fixes)

- **Keep the header row exactly as it is.** Don't rename or reorder columns. Extra columns are ignored. Keep the tab names too.
- **Dates:** `YYYY-MM-DD`, e.g. `2026-12-18`. In the workbook, the date columns are already set up, and any date Excel recognizes works.
- **Percentages:** plain numbers, e.g. `32`, not `32%` and not `0.32`. If you type `32%` into a spreadsheet, it's stored as `0.32`. We flag values like that rather than guess what you meant.
- **Money:** `1400000`, `$1,400,000` and `1,400,000` all work.
- **No empty rows**, and no totals or notes rows at the bottom.
- **`product_id` must match exactly** across all three tabs.
- **Don't use IDs starting with `EX-`.** Those belong to the example, and the brief will say the file looks like example data.

## What happens with blanks

We never guess a missing number.
- **Blank `weekly_hours`:** treated as 40, and noted in the brief.
- **Blank `sprint_length_weeks`:** treated as 2, and noted in the brief.
- **Contractor with no `contract_end_date`:** flagged as "roll-off exposure unknown".
- **Blank `target_release_date`** (when the column is used): listed as "no due date", and that product's schedule isn't checked.
- **Any other blank or unreadable value:** listed as a data issue. The affected numbers show as `n/a` until it's fixed.

Every issue is listed in the brief, so you can fix the file and upload it again.

## Saving the file

- **Excel:** save it as `.xlsx` and upload it.
- **Google Sheets:** upload the `.xlsx` to Google Drive and open it in Sheets. When you're done, choose **File → Download → Microsoft Excel (.xlsx)**, then upload that file. The website takes `.xlsx` only.
- **Running Meskhenet AI on your own computer?** The three CSV files in this folder (`budgets.csv`, `roster_allocations.csv`, `delivery_metrics.csv`) work too, with the same columns.

## Privacy, in short

| We need | We don't need |
|---|---|
| Budgets, allocation %, hourly rates (role-band averages OK), contract end dates, due dates, four sprint metrics per team | Real names, individual salaries, timesheets, access to Jira or Azure DevOps |

Reports identify people **only by `member_id`**. See the privacy policy on the Meskhenet AI site for the full details.
