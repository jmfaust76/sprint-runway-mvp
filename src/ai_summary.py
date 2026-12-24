"""Claude-written executive summary for the Meskhenet AI brief.

What leaves the machine: only computed forecast results — product IDs and names, dollar amounts, dates,
percentages, risk tiers and contractor member IDs. Never personal names, hourly rates or raw roster rows.

Accuracy guard: every number and date in Claude's text must match a value in the facts that were sent.
If anything doesn't match, or a person's name appears, the summary is rejected and the dashboard keeps
showing the rule-based key drivers instead.

The API key is read from ANTHROPIC_API_KEY: the environment, or a .env file in the project folder (git ignores it).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import anthropic
import pandas as pd

import forecast_engine as fe

MODEL = "claude-opus-5-5"
EFFORT = "medium"
MAX_TOKENS = 8000          # thinking is always on for this model and counts toward the limit
SUMMARY_FILENAME = "ai_summary.json"
DEMO_SUMMARY_PATH = fe.PROJECT_ROOT / "data" / "sample_ai_summary.json"

SYSTEM_PROMPT = """You write the executive summary at the top of a budget-runway brief. The readers are \
engineering leaders (VPs of Engineering, delivery directors, product owners) deciding what to do before a \
budget period ends. You receive the forecast results as JSON.

Write two parts, about 150 words in total:
1. One short paragraph (2 to 4 sentences): the overall picture. Say which products may run out of money and \
when, compared with the budget period end, and how much the healthy products have left over.
2. A line that says "Decisions needed:" followed by 3 to 5 bullets starting with "- ", soonest first. Take them \
from the "decisions" list in the facts: use each decision's own "decide_by" date and amount exactly, and never give a \
decision any other deadline. You may join two decisions for the same product on the same date into one bullet.

Rules:
- Use only numbers and dates that appear in the facts. You may write them in the same form or rounded \
(for example $72,000 or $72K, Dec 29 or December 29). Never add, subtract, multiply or average numbers to make \
new ones, and never estimate.
- A negative money_left_at_period_end value is a shortfall; describe it as a positive amount needed \
(for example "a $2,857 shortfall").
- Call each product by its product_name. Refer to contractors by how many there are (for example "3 contractors"), \
not by ID. Never guess names or roles.
- Use plain words: "at today's pace", "if work slips", "runs out", "spending" and "grace period". Don't write \
"base case", "slip case", "depletes", "burn" or "cliff buffer". Don't use long dashes.
- Money risk (risk_tier) and schedule are separate. If a product has a "schedule", you may say whether it \
finishes by its due date; a "Hard" deadline is a firm commitment, a "Soft" one is a target that can move.
- If a product's risk tier is "Insufficient Data", say its risk can't be assessed until the missing data is added.
- Plain, direct business English. No headings, no hype, no exclamation marks, no numbered lists."""


@dataclass
class Summary:
    text: str
    ok: bool
    problems: list[str] = field(default_factory=list)
    model: str = MODEL
    facts_hash: str = ""
    created_at_utc: str = ""
    request_id: str | None = None


class SummaryError(Exception):
    """A problem the person using the dashboard can act on; the message is shown as-is."""


# --------------------------------------------------------------------------------------
# Facts sent to Claude (computed results only)
# --------------------------------------------------------------------------------------
def _as_date(x) -> date | None:
    if x is None:
        return None
    if isinstance(x, pd.Timestamp):
        return None if pd.isna(x) else x.date()
    if isinstance(x, datetime):
        return x.date()
    return x if isinstance(x, date) else None


def _iso(x) -> str | None:
    d = _as_date(x)
    return d.isoformat() if d else None


def _whole(x) -> int | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(v) else int(round(v))


def build_facts(result: fe.ForecastResult) -> dict:
    cfg, K, P = result.config, result.kpis, result.products
    products = []
    for _, p in P.iterrows():
        pe, base = _as_date(p["period_end"]), _as_date(p["base_depletion_date"])
        rolloffs = [{
            "member_id": r["member_id"],
            "contract_end": _iso(r["contract_end_date"]),
            "inside_grace_period": bool(r.get("in_buffer")),
            "share_of_product_spending_pct": _whole(r["share_of_burn_pct"]),
        } for r in p["rolloff"]]
        days = (pe - base).days if pe and base else None
        backlog, deliver = _whole(p["remaining_backlog_points"]), p["base_deliverable_points"]
        products.append({
            "product_id": str(p["product_id"]),
            "product_name": str(p["display_name"]),
            "risk_tier": p["risk_tier"],
            "risk_reason": p["risk_reason"],
            "budget_period_end": _iso(pe),
            "money_left_now": _whole(p["remaining_budget"]),
            "weekly_spending": _whole(p["base_weekly_burn"]),
            "contractor_share_of_spending_pct": _whole(p["contractor_share_pct"]),
            "runs_out_normal_pace": _iso(base),
            "runs_out_if_work_slips": _iso(p["slip_depletion_date"]),
            "days_runs_out_before_period_end": days if days is not None and days > 0 else None,
            "days_runs_out_after_period_end": -days if days is not None and days < 0 else None,
            "money_left_at_period_end_normal_pace": _whole(p["base_gap_at_period_end"]),
            "money_left_at_period_end_if_work_slips": _whole(p["slip_gap_at_period_end"]),
            "backlog_points_left": backlog,
            "backlog_points_that_fit_normal_pace": (None if backlog is None or pd.isna(deliver)
                                                    else min(_whole(deliver), backlog)),
            "backlog_points_that_dont_fit_normal_pace": _whole(p["base_unfunded_points"]),
            "false_velocity": fe.has_flag(p["false_velocity"]),
            "contractor_rolloff_count": len(rolloffs),
            "contractor_rolloffs": rolloffs,
            "recommended_actions": list(p["actions"]),
        })
        due = _as_date(p["target_release_date"])
        if due:                                   # only when a due date exists, so older facts keep their hash
            base_v, slip_v = p["base_schedule_variance_days"], p["slip_schedule_variance_days"]
            weeks = lambda d: round(abs(d) / 7) if d is not None and not pd.isna(d) else None  # noqa: E731
            products[-1]["schedule"] = {
                "due_date": _iso(due),
                "deadline_type": p["deadline_type"],
                "status": p["schedule_status"],
                "finishes_normal_pace": _iso(p["base_completion_date"]),
                "finishes_if_work_slips": _iso(p["slip_completion_date"]),
                "weeks_late_normal_pace": weeks(base_v) if base_v is not None and not pd.isna(base_v) and base_v > 0 else None,
                "weeks_late_if_work_slips": weeks(slip_v) if slip_v is not None and not pd.isna(slip_v) and slip_v > 0 else None,
                "backlog_points_to_cut_to_meet_due_date": (_whole(p["points_to_cut_for_due_date"])
                                                           if p["schedule_status"] == "Late" else None),
                "money_runs_out_before_work_finishes": bool(p["money_runs_out_before_finish"]),
            }
    tiers = P["risk_tier"].value_counts()
    at_risk = P[P["risk_tier"].isin(["Critical", "Warning"])]
    healthy = P[P["risk_tier"] == "Healthy"]
    burn = K["portfolio_weekly_burn"]
    facts = {
        "as_of": cfg.as_of_date.isoformat(),
        "currency": "USD",
        "grace_period_weeks": cfg.cliff_buffer_weeks,
        "slip_spending_multiplier": cfg.slip_cost_multiplier,
        "portfolio": {
            "products": int(K["product_count"]),
            "products_at_risk": int(K["products_at_cliff_risk"]),
            "critical": int(tiers.get("Critical", 0)),
            "warning": int(tiers.get("Warning", 0)),
            "healthy": int(tiers.get("Healthy", 0)),
            "insufficient_data": int(tiers.get("Insufficient Data", 0)),
            "money_left_now": _whole(K["total_remaining_budget"]),
            "money_left_in_at_risk_products": _whole(at_risk["remaining_budget"].sum(skipna=True)),
            "healthy_products_left_over_at_period_end": _whole(healthy["base_gap_at_period_end"].clip(lower=0).sum(skipna=True)),
            "weekly_spending": _whole(burn),
            "employee_weekly_spending": _whole(K["portfolio_fte_weekly_burn"]),
            "contractor_weekly_spending": _whole(K["portfolio_contractor_weekly_burn"]),
            "contractor_share_of_spending_pct": _whole(K["portfolio_contractor_weekly_burn"] / burn * 100) if burn else None,
            "backlog_points_left": _whole(P["remaining_backlog_points"].sum(skipna=True)),
            "backlog_points_that_dont_fit_normal_pace": _whole(K["unfunded_backlog_points"]),
            "backlog_points_that_dont_fit_if_work_slips": _whole(K["slip_unfunded_backlog_points"]),
        },
        # The same dated decisions the dashboard and brief show (fe.leadership_decisions is the only source).
        "decisions": [{"decide_by": d.due.isoformat(), "decision": fe.decision_text(d, P),
                       "products": list(d.names), "amount": _whole(d.amount), "points": _whole(d.points),
                       "contractors": len(d.member_ids) or None}
                      for d in fe.leadership_decisions(P, cfg.as_of_date)],
        "products": products,
    }
    left_out = fe.uncounted_products(P)
    if left_out:                                  # only when it applies, so other facts keep their hash
        facts["products_not_counted_in_spending_because_costs_are_missing"] = left_out
    if K.get("products_with_due_date"):
        facts["portfolio"]["schedule"] = {"products_with_due_date": int(K["products_with_due_date"]),
                                          "late": int(K["products_late"]),
                                          "at_risk_if_work_slips": int(K["products_schedule_at_risk"])}
    return facts


def facts_hash(facts: dict) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:16]


# --------------------------------------------------------------------------------------
# Number check
# --------------------------------------------------------------------------------------
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATE_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
                      r"(?:,?\s+(\d{4}))?\b", re.I)
_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_NUM_RE = re.compile(r"(?<![\w.])(\$)?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(\s?[kKmM]\b)?(\s?%)?")
_ID_RE = re.compile(r"\b[A-Za-z]{2,}[-_][A-Za-z0-9-_]+\b")


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _numbers(obj):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield abs(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _numbers(v)


def _ids(facts: dict) -> list[str]:
    ids = [p["product_id"] for p in facts["products"]]
    ids += [p["product_name"] for p in facts["products"]]       # "Product 1" is a name, not a number
    ids += [r["member_id"] for p in facts["products"] for r in p["contractor_rolloffs"]]
    return sorted(set(ids), key=len, reverse=True)


def _scan(text: str, ids: list[str]) -> tuple[list[tuple[int, int, int | None, str]], list[tuple[float, str, str, int, str]]]:
    """Pull dates (month, day, year) and numbers (value, unit, kind, decimals) out of text."""
    for i in ids:
        text = text.replace(i, " ")
    text = _ID_RE.sub(" ", text)
    dates = []

    def take_date(m):
        dates.append((_MONTHS.index(m.group(1).lower()[:3]) + 1, int(m.group(2)),
                      int(m.group(3)) if m.group(3) else None, m.group(0)))
        return " "

    def take_iso(m):
        dates.append((int(m.group(2)), int(m.group(3)), int(m.group(1)), m.group(0)))
        return " "

    text = _ISO_RE.sub(take_iso, text)
    text = _DATE_RE.sub(take_date, text)
    nums = []
    for m in _NUM_RE.finditer(text):
        raw = m.group(2).replace(",", "")
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        unit = (m.group(3) or "").strip().lower()
        kind = "pct" if m.group(4) else "money" if m.group(1) else "num"
        nums.append((float(raw), unit, kind, decimals, m.group(0).strip()))
    return dates, nums


def check_summary(text: str, facts: dict, forbidden_names: list[str] = ()) -> list[str]:
    """Return the problems found; an empty list means every number and date is backed by the facts."""
    ids = _ids(facts)
    allowed_nums = set(_numbers(facts))
    allowed_dates: set[tuple[int, int]] = set()
    allowed_years: set[int] = set()
    for s in _strings(facts):
        dates, nums = _scan(s, ids)
        for mo, d, y, _ in dates:
            allowed_dates.add((mo, d))
            if y:
                allowed_years.add(y)
        for v, unit, _, _, _ in nums:
            allowed_nums.add(v * {"k": 1e3, "m": 1e6}.get(unit, 1))
    allowed_nums |= {float(y) for y in allowed_years}

    problems = []
    dates, nums = _scan(text, ids)
    for mo, d, y, raw in dates:
        if (mo, d) not in allowed_dates or (y is not None and y not in allowed_years):
            problems.append(f"date not in the forecast: {raw}")
    for v, unit, _, decimals, raw in nums:
        scale = {"k": 1e3, "m": 1e6}.get(unit, 1)
        if not any(round(a / scale, decimals) == v for a in allowed_nums):
            problems.append(f"number not in the forecast: {raw}")
    lowered = text.lower()
    for name in forbidden_names:
        if name and name.strip() and name.strip().lower() in lowered:
            problems.append(f"contains a person's name: {name.strip()}")
    return problems


# --------------------------------------------------------------------------------------
# Calling Claude
# --------------------------------------------------------------------------------------
def load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:          # python-dotenv is in requirements; stay usable without it
        return
    load_dotenv(fe.PROJECT_ROOT / ".env", override=False)


def api_key_available() -> bool:
    load_env()
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _user_prompt(facts: dict) -> str:
    return ("Here are the forecast results:\n<facts>\n" + json.dumps(facts, indent=1, default=str)
            + "\n</facts>\n\nWrite the executive summary.")


def write_summary(result: fe.ForecastResult, client=None) -> Summary:
    """Ask Claude for the summary and check it. Raises SummaryError with a message fit to show people."""
    facts = build_facts(result)
    if client is None:
        if not api_key_available():
            raise SummaryError("No Claude API key found. Add ANTHROPIC_API_KEY to the .env file in the project "
                               "folder, then restart the dashboard.")
        client = anthropic.Anthropic()
    try:
        response = client.messages.create(
            model=MODEL, max_tokens=MAX_TOKENS, system=SYSTEM_PROMPT, output_config={"effort": EFFORT},
            messages=[{"role": "user", "content": _user_prompt(facts)}],
        )
    except anthropic.AuthenticationError as exc:
        raise SummaryError("Claude didn't accept the API key. Check ANTHROPIC_API_KEY in your .env file.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise SummaryError("This API key isn't allowed to use Claude. Check its permissions in the Claude Console.") from exc
    except anthropic.RateLimitError as exc:
        raise SummaryError("Claude is busy or your API usage limit was reached. Try again in a minute.") from exc
    except anthropic.APIConnectionError as exc:
        raise SummaryError("Couldn't reach Claude. Check your internet connection and try again.") from exc
    except anthropic.APIStatusError as exc:
        detail = getattr(exc, "message", "") or ""
        raise SummaryError(f"Claude returned an error ({exc.status_code}): {detail[:200]}") from exc

    if response.stop_reason == "refusal":
        raise SummaryError("Claude declined to write this summary.")
    if response.stop_reason == "max_tokens":
        raise SummaryError("Claude's summary ran too long and was cut off. Try again.")
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
    if not text:
        raise SummaryError("Claude returned an empty summary. Try again.")
    names = result.member_burn["name"].dropna().astype(str).unique().tolist()
    problems = check_summary(text, facts, names)
    return Summary(text=text, ok=not problems, problems=problems, model=MODEL, facts_hash=facts_hash(facts),
                   created_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   request_id=getattr(response, "_request_id", None))


# --------------------------------------------------------------------------------------
# Saved summaries (per client output folder; the demo ships one for the sample data)
# --------------------------------------------------------------------------------------
def save_summary(summary: Summary, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(summary), indent=2), encoding="utf-8")
    return path


def load_summary(path: Path, expected_hash: str) -> Summary | None:
    """A saved, checked summary for exactly these forecast facts, or None."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        summary = Summary(**data)
    except (OSError, ValueError, TypeError):
        return None
    return summary if summary.ok and summary.facts_hash == expected_hash else None
