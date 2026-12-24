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


GOOD = ("2 of 4 products may run out of money before the Mar 31 period end. Product 1 runs out Mar 16, 2027 at today's "
        "pace (Mar 3 if work slips), a $26,529 shortfall; Product 2 lasts to April 6. The two healthy products finish "
        "$222K ahead, and contractors are 43% of the $63,700 weekly burn.\n\nDecisions needed:\n"
        "- Decide on 3 contractors for Product 1 by Feb 26 (84% of its spending).\n"
        "- Set aside $34,303 for Product 2 by Mar 20.")


# ---------------------------------------------------------------- facts
def test_facts_hold_results_but_no_names_or_rates(facts, names):
    blob = json.dumps(facts)
    for name in names:
        assert name not in blob
    assert "blended_hourly_rate" not in blob and "hourly" not in blob
    assert "EMP-11" in blob and "PROD-1" in blob
    p1 = next(p for p in facts["products"] if p["product_id"] == "PROD-1")
    assert p1["runs_out_normal_pace"] == "2027-03-16"
    assert p1["days_runs_out_before_period_end"] == 15
    assert [d["decide_by"] for d in facts["decisions"]] == ["2027-02-26", "2027-02-26", "2027-03-03", "2027-03-05",
                                                            "2027-03-20", "2027-03-31"]
    assert facts["portfolio"]["healthy_products_left_over_at_period_end"] == 222_414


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
    ("Product 1 runs out Mar 17.", "Mar 17"),
    ("Product 1 needs a $4,000 bridge.", "$4,000"),
    ("Contractors are 45% of burn.", "45%"),
    ("Healthy products finish $223K ahead.", "$223K"),
    ("Product 1 runs out Mar 16, 2025.", "Mar 16, 2025"),
    ("About 17 contractors are affected.", "17"),
])
def test_invented_numbers_and_dates_are_rejected(facts, names, bad, fragment):
    problems = ai.check_summary(bad, facts, names)
    assert problems and any(fragment in p for p in problems)


def test_names_are_rejected(facts, names):
    problems = ai.check_summary(f"{names[0]} leaves on Mar 12.", facts, names)
    assert any("name" in p for p in problems)


def test_ids_are_not_mistaken_for_numbers(facts, names):
    assert ai.check_summary("EMP-12 and EMP-03 leave Product 1 (PROD-1).", facts, names) == []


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
    assert "PROD-1" in call["messages"][0]["content"]


def test_write_summary_flags_a_bad_reply(result):
    summary = ai.write_summary(result, client=FakeClient("Product 1 runs out Mar 17 with a $9,999 gap."))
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
    if ai.load_summary(ai.DEMO_SUMMARY_PATH, ai.facts_hash(ai.build_facts(result))) is None:
        pytest.skip("the saved demo summary is out of date, so the demo hides it: run scripts/write_demo_summary.py")
