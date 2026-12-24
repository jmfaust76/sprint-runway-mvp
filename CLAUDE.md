# Meskhenet AI (formerly SprintRunway) — Development Team Budget, Runway & Turnover-Risk Forecaster

## 1. Role & Product Objective
You are collaborating on **Meskhenet AI** (formerly SprintRunway AI), a budget-burn, runway, scope-fit, and turnover-risk forecasting tool for software engineering and product leaders (VPs of Engineering, Delivery Directors, Product Owners, and Scrum Masters).
Your goal is to connect Agile delivery signals (velocity, throughput, carryover/rework, backlog scope) with financial realities (remaining product budgets, blended rates, FTE vs. contractor mix, contract end dates, and split team allocations) so leaders spot year-end budget cliffs early—before abrupt cuts trigger team turnover and knowledge loss.

## 2. Workflow & Change-Control Rules
- **Plan Before Major Changes:** Always propose a concise implementation or architecture plan and wait for explicit user approval before creating, deleting, or heavily refactoring files.
- **No Fabricated Numbers:** Never invent budgets, rates, dates, or ticket counts not present in input data; surface missing values explicitly.
- **No Timesheet Assumption:** Never require individual developer hour logs. Calculate sprint and weekly burn from `(allocation_pct / 100) * blended_hourly_rate * weekly_hours`, scaled to `sprint_length_weeks`.

## 3. Core MVP Scope & Architecture Rules
- **Stage 1 (MVP):** Support the four-tab workbook (Settings, Products, Team, Sprints, plus optional Advanced), the earlier three-tab workbook, and local CSVs (`budgets.csv`, `roster_allocations.csv`, `delivery_metrics.csv`), and generate:
  1. A local interactive Streamlit + Plotly web dashboard (`src/app.py`) with data-freshness timestamps and scenario controls.
  2. Structured exports in `/output`: an executive Markdown brief (`runway_and_risk_report.md`) and a machine-readable forecast table (`team_runway_forecast.csv`).
- **Stage 2 Ready:** Keep data ingestion modular behind clean loader functions so CSV/Google Sheet readers can later extend to scheduled Jira Cloud / Azure DevOps REST API syncs (hourly/daily) without rewriting forecasting math.
- **Dashboard & Output Requirements:** The dashboard and the brief must show:
  - Three views: Dashboard, Products, How it works. Use plain words on screen (money left, spending per week, if work slips), not Base / Slip / burn / cliff.
  - Five headline KPIs: total remaining budget, portfolio weekly burn (FTE vs. contractor), products at risk, unfunded backlog points (today's pace / if work slips), and due dates at risk.
  - A dated "Decisions needed" list, soonest first.
  - Per-product detail comparing Base and Slip: depletion dates, gap at `period_end`, runway against `period_end` and the cliff buffer, and any contractor decision date.
  - When `target_release_date` is given: the due date, projected finish (Base / Slip) and schedule status, shown separately from the money risk tier.
  - Recommended PO / Leadership actions per product.
  - A **What Changed / Executive Delta Summary** against the previous export (per client).
  - Data issues and freshness warnings surfaced as found, never silently filled in.
- **Export Privacy Rule:** Exported files (`output/*.md`, `output/*.csv`) MUST use `member_id` only and never include personal employee or contractor names. Full names may appear only in the local interactive dashboard UI.

## 4. Core Forecasting Math & Risk Guardrails
For each product/squad as of the configured `--as-of-date` (defaults to today):
- **Defaults & Cost Split:** When `weekly_hours` or `sprint_length_weeks` is blank, use 40 hours/week and 2-week sprints and log each use as an assumption. Track FTE and contractor burn separately and report the contractor share of burn.
- **Burn & Scenario Runway Projections:**
  - **Base Case:** Current weekly/sprint burn rate and trailing velocity/throughput adjusted for carryover/rework drag: net velocity = velocity × (1 − carryover %) × (1 − rework %), each rate capped at 95%.
  - **Optimistic Case:** Burn rate equal to Base (same depletion date), with +10% velocity upside and 50% lower carryover/rework drag to show scope-fit upside.
  - **Slip / Rework Risk Case:** Applies the configurable slip/rework multiplier (default `1.20x`) to weekly burn (modeling surge/backfill cost) and raises the carryover and rework rates by 20% each (rate × 1.20, default `slip_drag_increase` 0.20) before computing net velocity. This is not a flat 20% cut to net velocity.
  - Compute exact **Projected Depletion Date** and **Runway Variance (Days/Weeks)** relative to `period_end`.
- **Risk Tiers** (cliff buffer, shown to users as the "grace period", defaults to 2 weeks after `period_end`):
  - **Critical:** the Base case runs out before `period_end`.
  - **Warning:** the Slip case runs out before `period_end`, or the Base case runs out inside the cliff buffer.
  - **Healthy:** the Base case lasts past `period_end` plus the buffer, and the Slip case lasts past `period_end`.
  - **Insufficient Data:** budget, burn or `period_end` is missing; never guess a tier.
- **Contractor Roll-Off & Turnover Cliff Signals:**
  - Explicitly evaluate `contract_end_date` in `roster_allocations.csv`. When any contractor's `contract_end_date` precedes `period_end` (or falls within the cliff buffer), raise an explicit **Contractor Roll-Off / Knowledge-Loss Risk Flag**.
  - Keep burn flat through `period_end` by default (assuming backfill/extension cost), while supporting an optional toggle (`Honor Contract End Dates`) to model headcount drop-off.
- **Scope & Quality Guardrails:**
  - Compare `remaining_backlog_points` against affordable capacity before depletion (`affordable_sprints * effective_net_velocity`).
  - Flag **False Velocity** when nominal velocity is steady but `carryover_pct` or `rework_pct` is high, and **Context-Switching Risk** when team members are split across products (`allocation_pct < 100%`).
- **Schedule vs. Due Date (optional `target_release_date`, `deadline_type` Hard/Soft in `budgets`):**
  - Projected finish = as-of + (`remaining_backlog_points` / scenario net velocity) sprints × `sprint_length_weeks`, per scenario. Money does not change the finish date.
  - Schedule status: **Late** (Base finishes after the due date), **At risk** (Base on time, Slip late), **On track** (both on time), **Can't estimate** (velocity/backlog missing), **No due date**. Never fold schedule into the money risk tier.
  - For Late products, points to cut = backlog − points deliverable by the earlier of the due date and Base depletion. Flag when Base money runs out before the Base finish. A blank due date (when the column exists) is a data issue, never guessed; a missing column means schedule checks don't run.
- **Example data:** product IDs starting `EX-` come from the template's example. Brief and dashboard say so; on a free trial, uploads where every product is `EX-` don't use a trial upload (separately capped).

## 5. Business Plan & Go-To-Market (GTM) Support
When asked to work on business strategy, investor/pilot materials, or `BUSINESS_PLAN.md`, anchor recommendations on:
- **ICP & Buyers:** Mid-market and enterprise Engineering VPs, PMO/Delivery Directors, Product Owners, and Scrum Masters running multi-squad Agile teams with mixed FTE/contractor rosters.
- **Pilot Positioning:** "Zero-IT-friction CSV/Sheet diagnostic in 48 hours" (Stage 1) before requesting read-only Jira/Azure DevOps API access (Stage 2).
- **Packaging & Roadmap:** Free/Diagnostic Snapshot $\rightarrow$ Team/Portfolio Subscription (automated daily/hourly Jira & ADO sync + Slack/Teams cliff alerts) $\rightarrow$ Enterprise Governance.

## Brand & Design
Meskhenet AI brand guidelines (logos, colors, typography, light/dark theme) are imported below.
Follow them for all dashboard, chart and brief styling. Light mode is the default.
@mybrand.md
