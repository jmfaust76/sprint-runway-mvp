"""Claude summary: what is sent, the number check, and error handling. No real API calls."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import ai_summary as ai


@pytest.fixture(scope="module")
def facts(result):
    return ai.build_facts(result)


@pytest.fixture(scope="module")
def names(result):
    return result.member_burn["name"].dropna().unique().tolist()


GOOD = ("2 of 4 products may run out of money before the Dec 31 period end. GAMMA runs out Dec 29, 2026 at today's "
        "pace (Dec 23 if work slips), a $2,857 shortfall; ALPHA lasts to January 5. The two healthy products finish "
        "$330K ahead, and contractors are 43% of the $63,700 weekly burn.\n\nDecisions needed:\n"
        "- Decide on EMP-11, EMP-12 and EMP-03 for GAMMA by Dec 1 (84% of its burn rolls off).\n"
        "- Pre-approve a $7,486 contingency for ALPHA before its contractors leave Dec 18.")


# ---------------------------------------------------------------- facts
def test_facts_hold_results_but_no_names_or_rates(facts, names):
    blob = json.dumps(facts)
    for name in names:
        assert name not in blob
    assert "blended_hourly_rate" not in blob and "hourly" not in blob
    assert "EMP-11" in blob and "PROD-GAMMA" in blob
    gamma = next(p for p in facts["products"] if p["product_id"] == "PROD-GAMMA")
    assert gamma["runs_out_normal_pace"] == "2026-12-29"
    assert gamma["days_runs_out_before_period_end"] == 2
    assert gamma["decide_on_contractors_by"] == "2026-12-01"
    assert facts["portfolio"]["healthy_products_left_over_at_period_end"] == 330_429


def test_facts_hash_is_stable_and_scenario_sensitive(result, bundle, cfg, tmp_path):
    import forecast_engine as fe
    again = fe.run_forecast(bundle, cfg, tmp_path)
    assert ai.facts_hash(ai.build_facts(again)) == ai.facts_hash(ai.build_facts(result))
    other = fe.run_forecast(bundle, fe.ForecastConfig(as_of_date=cfg.as_of_date, cliff_buffer_weeks=6), tmp_path)
    assert ai.facts_hash(ai.build_facts(other)) != ai.facts_hash(ai.build_facts(result))


# ---------------------------------------------------------------- number check
def test_grounded_summary_passes(facts, names):
    assert ai.check_summary(GOOD, facts, names) == []


@pytest.mark.parametrize("bad, fragment", [
    ("GAMMA runs out Dec 30.", "Dec 30"),
    ("GAMMA needs a $4,000 bridge.", "$4,000"),
    ("Contractors are 45% of burn.", "45%"),
    ("Healthy products finish $331K ahead.", "$331K"),
    ("GAMMA runs out Dec 29, 2025.", "Dec 29, 2025"),
    ("About 17 contractors are affected.", "17"),
])
def test_invented_numbers_and_dates_are_rejected(facts, names, bad, fragment):
    problems = ai.check_summary(bad, facts, names)
    assert problems and any(fragment in p for p in problems)


def test_names_are_rejected(facts, names):
    problems = ai.check_summary(f"{names[0]} leaves on Dec 15.", facts, names)
    assert any("name" in p for p in problems)


def test_ids_are_not_mistaken_for_numbers(facts, names):
    assert ai.check_summary("EMP-12 and EMP-03 leave GAMMA (PROD-GAMMA).", facts, names) == []


# ---------------------------------------------------------------- calling Claude (fake client)
class FakeClient:
    def __init__(self, text="", stop_reason="end_turn", error=None):
        self.calls = []
        self._text, self._stop, self._error = text, stop_reason, error
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self._text)],
                               stop_reason=self._stop, _request_id="req_test")


def test_write_summary_sends_facts_and_checks_the_reply(result):
    client = FakeClient(GOOD)
    summary = ai.write_summary(result, client=client)
    assert summary.ok and summary.text == GOOD and summary.request_id == "req_test"
    call = client.calls[0]
    assert call["model"] == ai.MODEL and call["output_config"] == {"effort": ai.EFFORT}
    assert "PROD-GAMMA" in call["messages"][0]["content"]


def test_write_summary_flags_a_bad_reply(result):
    summary = ai.write_summary(result, client=FakeClient("GAMMA runs out Dec 30 with a $9,999 gap."))
    assert not summary.ok and len(summary.problems) == 2


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_write_summary_reports_unusable_stops(result, stop):
    with pytest.raises(ai.SummaryError):
        ai.write_summary(result, client=FakeClient(GOOD, stop_reason=stop))


def test_write_summary_turns_api_errors_into_plain_messages(result):
    import anthropic
    import httpx2
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.AuthenticationError("bad key", response=httpx2.Response(401, request=req), body=None)
    with pytest.raises(ai.SummaryError, match="API key"):
        ai.write_summary(result, client=FakeClient(error=err))


def test_missing_key_is_explained(result, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ai, "load_env", lambda: None)
    with pytest.raises(ai.SummaryError, match="ANTHROPIC_API_KEY"):
        ai.write_summary(result)


# ---------------------------------------------------------------- saving
def test_saved_summary_only_loads_for_the_same_facts(result, tmp_path):
    summary = ai.write_summary(result, client=FakeClient(GOOD))
    path = ai.save_summary(summary, tmp_path / ai.SUMMARY_FILENAME)
    assert ai.load_summary(path, summary.facts_hash).text == GOOD
    assert ai.load_summary(path, "different") is None
    assert ai.load_summary(tmp_path / "missing.json", summary.facts_hash) is None


def test_demo_summary_matches_the_demo_scenario_when_present(result):
    if not ai.DEMO_SUMMARY_PATH.exists():
        pytest.skip("demo summary not generated yet (scripts/write_demo_summary.py)")
    assert ai.load_summary(ai.DEMO_SUMMARY_PATH, ai.facts_hash(ai.build_facts(result))) is not None
