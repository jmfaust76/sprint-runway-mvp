# Meskhenet AI

**Budget-burn, runway, scope-fit and turnover-risk forecasting for engineering teams, without timesheets.**

Meskhenet AI joins agile delivery signals (velocity, carryover, rework, backlog) with the money side (remaining budget, blended rates, FTE vs. contractor mix, contract end dates, split allocations). The goal is to show engineering and product leaders a year-end budget cliff *before* it forces abrupt cuts.

## What it shows

- **When each product's budget runs out**, in Base, Optimistic and Slip scenarios, and how far that lands before or after the period end.
- **How much backlog fits** before the money runs out, and how many points are unfunded.
- **Risk flags:**
  - **False Velocity:** high carryover or rework hiding behind steady velocity.
  - **Context-Switching:** people split across products.
  - **Contractor Roll-Off:** contracts ending before period end or inside the grace period after it.
- **Recommended actions** for Product Owners and leadership, such as a bridge-funding amount, a decide-by date for contractor renewals, or a descoping target.

## Quick start

Tested with Python 3.14.

```bash
git clone https://github.com/jmfaust76/sprint-runway-mvp.git
cd sprint-runway-mvp
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**Dashboard.** This opens at http://localhost:8501 and runs on the bundled sample data:

```bash
streamlit run src/app.py
```

The page has three views. **Dashboard** answers the main questions on one page: headline, four numbers, money left by product, decisions needed, finish dates and an all-products table. **Products** has the details and recommended actions for each product. **How it works** explains the forecast and holds the what-if settings (forecast date, grace period, slip cost, contractor end dates), what changed since the last export, and the data notes. The top bar also has a **Client** picker (see [Client folders](#client-folders)) and **Write reports**. It works on desktop and phone screens, in light or dark. Edits to the input files are picked up the next time you interact with or reload the page.

**Command line.** This writes a Markdown brief and a forecast CSV to `output/`:

```bash
python src/forecast_engine.py --as-of-date 2026-12-24
```

| Option | Default | Meaning |
|---|---|---|
| `--as-of-date` | today | Date the inputs are valid on (`YYYY-MM-DD`) |
| `--cliff-buffer-weeks` | `2` | Window after period end that still counts as Warning |
| `--slip-multiplier` | `1.2` | Weekly burn multiplier in the Slip case |
| `--honor-contract-end-dates` | off | Stop contractor burn after `contract_end_date` |
| `--data-dir` | `data/` | A client folder (one `.xlsx` workbook or the three CSVs), or the `.xlsx` file itself |
| `--output-dir` | `output/` for the sample data, otherwise `<client folder>/output` | Where the brief, CSV and "What Changed" baseline are written |

## Inputs

**One workbook with four short tabs** (recommended):

| Tab | Contains |
|---|---|
| Settings | Company name, today's date, budget period end, hours per week, sprint length |
| Products | Annual budget, money left, work left and due date per product |
| Team | Role, employee or contractor, product, % of time, hourly rate and contract end per person |
| Sprints | Points planned per sprint, % not finished and % redone per product |
| Advanced (optional) | Deadline type, active blockers, items finished per sprint, period start, release note |

Products are matched by name, and member IDs are generated. The blank workbook is [`meskhenet_inputs.xlsx`](templates/meskhenet_inputs.xlsx), with drop-downs and number checks built in. The [fill-in guide](templates/FILL_IN_GUIDE.md) explains every column and how to pull the sprint numbers from Jira or Azure DevOps.

**Also accepted:** the earlier workbook with `budgets`, `roster_allocations` and `delivery_metrics` tabs, or the same three tables as CSV files (blank ones are in [`templates/`](templates/)).

### Client folders

Keep each client's data in its own folder, **outside this repo**. Real budgets and rates don't belong in a public repository.

```text
~/sprintrunway-clients/
  acme/
    Acme inputs.xlsx      # one workbook (any name), or the three CSVs
    output/               # created automatically: brief, forecast CSV, "What Changed" baseline
```

- **Dashboard:** pick the client from the **Client** drop-down in the top bar; it always shows whose numbers are on screen. **Write reports** saves to that client's `output/`, so clients never overwrite each other.
- **Command line:**

  ```bash
  python src/forecast_engine.py --as-of-date 2026-11-30 --data-dir ~/sprintrunway-clients/acme
  ```

- **Different location:** to keep client folders elsewhere, set `SPRINTRUNWAY_CLIENTS_DIR` before starting the dashboard. The dashboard ignores a clients folder placed inside the repo.
- **Ambiguous folders:** a folder with two workbooks, or with both a workbook and CSVs, shows an error rather than guessing which to use.

## How the forecast works

- **Burn:** `(allocation_pct / 100) × blended_hourly_rate × weekly_hours`, per person per product, split into FTE and contractor. No hour logs.
- **Net velocity:** `committed velocity × (1 − carryover%) × (1 − rework%)`.
- **Scenarios:**

  | Scenario | Burn | Velocity | Carryover / rework drag |
  |---|---|---|---|
  | Base | current | as reported | as reported |
  | Optimistic | same as Base | +10% | −50% |
  | Slip | ×1.20 | as reported | +20% |

- **Scope fit:** `affordable sprints × net velocity`, compared with the remaining backlog.
- **Risk tier:**
  - 🔴 **Critical:** Base runs out before period end.
  - 🟠 **Warning:** Slip runs out before period end, or Base runs out within the grace period after it (2 weeks by default).
  - 🟢 **Healthy:** otherwise.
  - ⚪ **Insufficient Data:** budget, roster or period end is missing.
- **Flag thresholds:**
  - False Velocity at carryover ≥ 25% or rework ≥ 15%.
  - Context-Switching at any allocation below 100%.
  - Blocker escalation at 3 or more active blockers.

Every assumption in effect is printed in the dashboard and in the brief.

## Outputs

- **Dashboard** (`src/app.py`): the three views described above.
- **`output/runway_and_risk_report.md`:** an executive brief.
- **`output/team_runway_forecast.csv`:** a machine-readable table with one row per product per scenario.

Exports identify people **only by `member_id`**. Names appear only in the local dashboard.

## Executive summary written by Claude (optional)

The Dashboard can show a short plain-English summary written by Claude, and the brief includes it once written.

- **Turn it on:** copy `.env.example` to `.env`, paste your key from [console.anthropic.com](https://console.anthropic.com) after `ANTHROPIC_API_KEY=`, and restart the dashboard. Git ignores `.env`; never commit or share the key.
- **What is sent:** only computed forecast results (product names, dollar amounts, dates, percentages, risk tiers and contractor member IDs). Never personal names, hourly rates or roster rows.
- **When it runs:** only when someone clicks **Write summary with Claude**. Each summary costs a few cents of API credit and is saved per client and scenario in that client's `output/ai_summary.json`.
- **Number check:** every number and date in Claude's text must match the forecast, and no person's name may appear. Otherwise the draft is rejected and the dashboard shows why.
- **Public demo:** shows a summary written ahead of time (`data/sample_ai_summary.json`, made with `python scripts/write_demo_summary.py`), so visitors never use your API credits.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover the burn math, scenarios, risk tiers, contractor roll-off, export privacy, the summary's number check (with a fake Claude client, so no API calls) and a headless run of the dashboard. Run them before every commit.

## Data principles

- **No timesheets.** Burn comes from allocations and rates.
- **No invented numbers.** Missing or invalid inputs are listed as data issues, never quietly filled in. The two documented defaults (40 h/week, 2-week sprints) are flagged whenever they're used.
- **No personal names in exports.**
- **The sample data is fictional:** a four-product portfolio with synthetic labels such as `Dev 1`.

## Project layout

```text
src/
  forecast_engine.py   # loaders, validation, forecasting math, exporters, CLI
  app.py               # Streamlit dashboard: controls, caching and layout
  ui.py                # dashboard look: CSS, HTML pieces and the Plotly runway chart
  workbook.py          # builds the blank template and the filled-in example
  portal.py            # sign-in, uploads and trials
  ai_summary.py        # Claude-written executive summary and its number check
.streamlit/config.toml # theme (Apple SF Pro font, colors)
data/                  # fictional sample inputs
templates/             # blank input workbook and CSVs + fill-in guide
scripts/
  build_input_workbook.py   # regenerates templates/meskhenet_inputs.xlsx from src/workbook.py
  write_demo_summary.py     # writes the demo's Claude summary for the sample data
tests/                 # pytest suite
output/                # generated briefs and forecasts for the sample data (gitignored)
```

## Roadmap

- Load the input tables from published Google Sheets, with a scheduled refresh.
- Read-only Jira Cloud and Azure DevOps connectors for delivery metrics.
- Hosted dashboard with Slack / Teams alerts when a product's risk tier changes.
- Throughput-based scope fit for teams that don't use story points.

## License

Copyright © 2026 jmfaust76. All rights reserved. The source is published for viewing; no license is granted to use, copy, modify or distribute it.
