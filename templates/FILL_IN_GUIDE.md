# Meskhenet AI: Fill-In Guide

Fill in **four short tabs**: Settings, Products, Team and Sprints. Upload the file on your Meskhenet AI page, and **within about a minute** you get:
- a dashboard showing which products may run out of money, which will miss their due date, and the decisions needed, with dates;
- a brief you can download; and
- a forecast table (CSV).

You don't need timesheets, Jira access or real names. Expect about an hour the first time. Most of it is pulling three numbers per team from your sprint reports.

**Start here:**
1. On your Meskhenet AI page, click **Blank template**.
2. Want to see a finished one first? Click **Filled-in example**. You can upload it as it is. On a free trial, that doesn't use up one of your uploads.
3. Pull every number as of the same day, ideally today.

---

## 1. Settings: typed once

| Setting | What to enter |
|---|---|
| Company name | Your company's name. (`Sample Business` is the example's name, so use your own.) |
| Today's date | The day your numbers are from. The forecast starts here. |
| Budget period ends | Last day of the budget period, e.g. `2027-03-31` |
| Hours per week | Usually `40`. Applies to everyone. |
| Sprint length (weeks) | Usually `2`. Applies to every team. |

## 2. Products: one row per product

| Column | What to enter |
|---|---|
| Product | Any name you like. The other tabs pick from this list, so there are no IDs to match. |
| Annual budget ($) | The full budget for the year |
| Money left ($) | What's left on the date in Settings |
| Work left (points) | Points still to deliver, in the same scale the team uses for its sprints |
| Due date | When the work is due. Leave it blank if there's no date. |

## 3. Team: one row per person per product

Someone split 50/50 gets **two rows with the same label**.

| Column | What to enter |
|---|---|
| Person (any label) | `Dev 1` or `QA 2` works fine. Real names aren't needed. The same label means the same person. |
| Role | e.g. `Backend Engineer`, `QA Engineer`, `Product Owner` |
| Employee or contractor | Choose from the list |
| Product | Choose from the list |
| % of time | Share of this person's time on this product. One person's rows shouldn't add up to more than 100. |
| Hourly rate ($) | For employees, a loaded cost (salary + benefits + overhead ÷ hours). For contractors, the bill rate. **Averages by role are fine.** |
| Contract ends (contractors) | The last day of the contract. Leave it blank for employees. |

## 4. Sprints: one row per product

Use the **same last 3 to 6 finished sprints** for every number in a row.

| Column | What to enter | Where to find it |
|---|---|---|
| Points planned per sprint | **Average points planned at the start of a sprint**, *not* the points completed | Jira Velocity Chart: the **Commitment** bar. Azure DevOps Velocity widget: **Planned**. |
| % not finished | Share of planned points not done by the end of the sprint: `(planned − completed) ÷ planned × 100`. If more was completed than planned, enter `0`. | Same chart: Commitment vs. Completed (Azure DevOps: Planned vs. Completed) |
| % redone | Share of finished points spent fixing or redoing work already marked done. If bugs aren't pointed, use item counts instead. | A filter on bugs and reopened issues in those sprints |

> **Why planned, not completed?** We take the unfinished work off ourselves. If you enter completed points, it gets taken off twice, and your finish dates look worse than they are.

## Advanced (optional)

Leave this tab empty unless you want the extra detail. One row per product.

| Column | What to enter |
|---|---|
| Deadline type (Hard or Soft) | `Hard` for a contract, regulatory or customer promise. `Soft` for an internal target that could move. |
| Active blockers | How many items are blocked right now |
| Items finished per sprint | Average number of items finished per sprint, of any type |
| Budget period starts | First day of the budget period |
| Release note | The release this budget pays for |

---

## How the due date is used

For each product, Meskhenet AI works out when the remaining work will be done at today's pace, and again if work slips:
- 🟢 **On track**: done by the due date, even if work slips.
- 🟠 **At risk**: on time at today's pace, late if work slips.
- 🔴 **Late**: late even at today's pace. You'll see by how many days, and roughly how many points to cut to make the date.

This is separate from the money risk (Critical / Warning / Healthy).

## Tips that prevent most fixes

- **Keep the tab names and header rows as they are.**
- **Dates:** any date Excel recognizes works, e.g. `2027-03-31`.
- **Percentages:** type `32` for 32%, not `32%` or `0.32`. We flag values like `0.32` rather than guess what you meant.
- **No totals or notes rows** at the bottom of a tab.

## What happens with blanks

We never guess a missing number.
- **Hours per week or sprint length:** 40 hours and 2 weeks are used, and noted.
- **Contractor with no contract end date:** listed, because we can't tell when they leave.
- **No due date:** listed, and that product's schedule isn't checked.
- **Blank hourly rate or % of time:** listed, and that product shows **Insufficient data** until it's filled in. One missing cost would make the money look like it lasts longer than it does.
- **Anything else blank or unreadable:** listed with its tab, row and column.

Fix the file and upload it again whenever you like.

## Saving the file

- **Excel:** save it as `.xlsx` and upload it.
- **Google Sheets:** upload the `.xlsx` to Google Drive and open it in Sheets. When you're done, choose **File → Download → Microsoft Excel (.xlsx)**, then upload that file.
- **Using the earlier three-tab template?** Those files still work. You don't need to redo them.

## Privacy, in short

| We need | We don't need |
|---|---|
| Budgets, % of time, hourly rates (averages by role are fine), contract end dates, due dates, three sprint numbers per team | Real names, individual salaries, timesheets, access to Jira or Azure DevOps |

Downloaded reports identify people **only by an ID we make up** (such as `EMP-01`), never by the label you typed. See the privacy policy on the Meskhenet AI site for the full details.
