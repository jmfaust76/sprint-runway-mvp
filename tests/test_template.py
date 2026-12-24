"""The simplified template: builder and loader agree, IDs are generated, problems are explained in plain words."""

from __future__ import annotations

import io
from datetime import date, timedelta

import openpyxl
import pandas as pd
import pytest

import forecast_engine as fe
import portal as pt
import workbook
from conftest import AS_OF

TABS = ["Settings", "Products", "Team", "Sprints", "Advanced (optional)"]


def _write(tmp_path, change=None, today=AS_OF):
    """The filled-in example, optionally edited, saved to disk."""
    wb = openpyxl.load_workbook(io.BytesIO(workbook.example_workbook(today)))
    if change:
        change(wb)
    f = tmp_path / "client.xlsx"
    wb.save(f)
    return f


def _load(f, cfg=None):
    return fe.load_all(f, cfg or fe.ForecastConfig(as_of_date=AS_OF))


def _real_company(wb):
    wb["Settings"]["B2"] = "Acme"


# ---------------------------------------------------------------- the blank file
def test_blank_template_has_four_short_tabs_and_21_things_to_fill_in():
    wb = openpyxl.load_workbook(io.BytesIO(workbook.blank_template()))
    assert wb.sheetnames == TABS
    headers = {t: [c.value for c in wb[t][1]] for t in TABS[1:]}
    assert headers["Products"] == ["Product", "Annual budget ($)", "Money left ($)", "Work left (points)", "Due date"]
    assert headers["Team"][0] == "Person (any label)" and len(headers["Team"]) == 7
    assert headers["Sprints"] == ["Product", "Points planned per sprint", "% not finished", "% redone"]
    assert 5 + sum(len(headers[t]) for t in ("Products", "Team", "Sprints")) == 21
    assert [wb["Settings"][f"B{r}"].value for r in range(2, 7)] == [None, None, None, 40, 2]
    lists = [dv.formula1 for dv in wb["Team"].data_validations.dataValidation if dv.type == "list"]
    assert '"Employee,Contractor"' in lists and any(f.startswith("Products!") for f in lists)


def test_shipped_template_matches_the_builder():
    shipped = openpyxl.load_workbook(fe.PROJECT_ROOT / "templates" / "meskhenet_inputs.xlsx")
    fresh = openpyxl.load_workbook(io.BytesIO(workbook.blank_template()))
    for t in TABS:
        assert [[c.value for c in r] for r in shipped[t].iter_rows()] == [[c.value for c in r] for r in fresh[t].iter_rows()], \
            "run scripts/build_input_workbook.py"


def test_blank_template_upload_is_explained(tmp_path):
    f = tmp_path / "blank.xlsx"
    f.write_bytes(workbook.blank_template())
    with pytest.raises(fe.InputSourceError, match="Products tab has no rows"):
        _load(f)


# ---------------------------------------------------------------- the filled-in example
def test_example_gives_exactly_the_demo_forecast(tmp_path, result):
    bundle = _load(_write(tmp_path))
    r = fe.run_forecast(bundle, fe.ForecastConfig(as_of_date=bundle.as_of), tmp_path)
    assert bundle.as_of == AS_OF and bundle.issues == [] and r.freshness_warnings == []
    cols = ["product_name", "risk_tier", "schedule_status", "base_depletion_date", "slip_depletion_date", "base_completion_date",
            "slip_completion_date", "base_weekly_burn", "active_blockers"]
    pd.testing.assert_frame_equal(r.products[cols], result.products[cols])
    assert r.kpis == result.kpis


@pytest.mark.parametrize("today", [date(2026, 12, 3), date(2027, 2, 28), date(2027, 7, 15), date(2028, 2, 29)])
def test_example_shows_the_same_story_on_any_day(today, tmp_path):
    bundle = _load(_write(tmp_path, today=today))
    r = fe.run_forecast(bundle, fe.ForecastConfig(as_of_date=today), tmp_path)
    assert list(zip(r.products["risk_tier"], r.products["schedule_status"])) == [
        ("Critical", "Late"), ("Warning", "At risk"), ("Healthy", "On track"), ("Healthy", "On track")]
    assert fe.is_example_data(bundle.budgets, every=True)
    assert "looks like the Meskhenet AI example data" in fe.render_markdown_report(r, bundle)
    assert not fe.is_example_data(_load(_write(tmp_path, _real_company, today)).budgets)


# ---------------------------------------------------------------- generated IDs and matching
def test_people_get_ids_and_splits_stay_one_person(tmp_path):
    def change(wb):
        _real_company(wb)
        for row in wb["Team"].iter_rows(min_row=2):
            if row[0].value == "Dev 2" and row[3].value == "Product 2":
                row[0].value = "  dev  2 "                      # same person, typed differently
    bundle = _load(_write(tmp_path, change))
    ids = bundle.roster["member_id"]
    assert ids.nunique() == 15 and ids.str.fullmatch(r"EMP-\d\d").all()
    dev2 = bundle.roster[bundle.roster["name"].str.split().str.join(" ").str.lower() == "dev 2"]
    assert len(dev2) == 2 and dev2["member_id"].nunique() == 1


def test_exports_never_show_the_labels_people_typed(tmp_path):
    def change(wb):
        _real_company(wb)
        wb["Team"]["A2"] = "Priya Raman"
        wb["Team"]["F2"] = None                                 # a problem on that row, so it's in the notes too
    bundle = _load(_write(tmp_path, change))
    r = fe.run_forecast(bundle, fe.ForecastConfig(as_of_date=AS_OF), tmp_path)
    paths = fe.write_outputs(r, bundle, tmp_path / "out")
    text = paths["report"].read_text() + paths["forecast"].read_text()
    assert "Priya" not in text and "Raman" not in text and "EMP-" in text
    assert "Team tab, row 2" in text and "Hourly rate ($): missing value" in text
    assert "Spending for this product can't be worked out" in text


def test_product_names_match_in_any_capitalization_and_tabs_may_be_numbered(tmp_path):
    def change(wb):
        _real_company(wb)
        wb["Sprints"]["A2"] = " product 1 "
        wb["Products"].title = "2. Products"
    bundle = _load(_write(tmp_path, change))
    assert bundle.issues == [] and set(bundle.metrics["product_id"]) == set(bundle.budgets["product_id"])


# ---------------------------------------------------------------- problems, in the template's own words
def test_problems_name_the_tab_row_and_header(tmp_path):
    def change(wb):
        _real_company(wb)
        wb["Settings"]["B5"], wb["Settings"]["B6"] = None, "two"
        wb["Products"]["C3"], wb["Products"]["E4"] = "lots", None
        wb["Team"]["C2"], wb["Team"]["D3"], wb["Team"]["D4"] = None, "Produkt 1", None
        wb["Sprints"]["C2"] = 0.38
    text = "\n".join(map(str, _load(_write(tmp_path, change)).issues))
    for expected in ("Settings tab, row 5, Hours per week: blank, so 40 is used",
                     "Settings tab, row 6, Sprint length (weeks): not a number: 'two', so 2 is used",
                     "Products tab, row 3 (Product 2), Money left ($): not a number: 'lots'",
                     "Products tab, row 4 (Product 3), Due date: no due date",
                     "Team tab, row 2 (Product 2), Employee or contractor: blank, so this person is counted as an employee",
                     "Team tab, row 4, Product: no product chosen",
                     "(Produkt 1)", "isn't in the Products tab",
                     "Sprints tab, row 2 (Product 1), % not finished: value 0.38 looks like a fraction"):
        assert expected in text, f"{expected}\n---\n{text}"
    for code in ("remaining_budget", "allocation_pct", "period_start", "active_blockers", "roster", "last_synced"):
        assert code not in text


def test_blank_settings_are_reported_once_and_not_guessed(tmp_path):
    def change(wb):
        _real_company(wb)
        wb["Settings"]["B3"] = wb["Settings"]["B4"] = None
    bundle = _load(_write(tmp_path, change))
    assert bundle.as_of is None and len(bundle.issues) == 2
    r = fe.run_forecast(bundle, fe.ForecastConfig(as_of_date=AS_OF), tmp_path)
    assert set(r.products["risk_tier"]) == {"Insufficient Data"}


def test_advanced_tab_is_optional_but_used_when_filled(tmp_path):
    def drop(wb):
        _real_company(wb)
        del wb["Advanced (optional)"]
    assert _load(_write(tmp_path, drop)).issues == []

    def hard(wb):
        _real_company(wb)
        wb["Advanced (optional)"]["B2"] = "Hard"
    b = _load(_write(tmp_path, hard)).budgets.set_index("product_id")
    assert b.loc["Product 1", "deadline_type"] == "Hard" and b.loc["Product 2", "deadline_type"] is None


def test_renamed_header_and_missing_tab_are_explained(tmp_path):
    def rename(wb):
        _real_company(wb)
        wb["Products"]["C1"] = "Cash"
    issues = [str(i) for i in _load(_write(tmp_path, rename)).issues]
    assert len(issues) == 1 and "Money left ($): column not found" in issues[0]

    with pytest.raises(fe.InputSourceError, match=r"missing tab\(s\): Sprints"):
        _load(_write(tmp_path, lambda wb: wb.remove(wb["Sprints"])))


# ---------------------------------------------------------------- upload
def test_upload_forecasts_from_the_date_in_the_file(tmp_path):
    store = pt.LocalStore(tmp_path / "portal")
    client = pt.Client("acme", "Acme", ["vp@acme.com"])
    store.save_client(client)
    day = date.today() - timedelta(days=9)
    cfg = fe.ForecastConfig(as_of_date=date.today())
    pt.process_upload(store, client, "a.xlsx", _write(tmp_path, _real_company, day).read_bytes(), "vp@acme.com", cfg, write_summary=False)
    assert f"**As-of:** {day.isoformat()}" in (store.output_dir("acme") / fe.REPORT_FILENAME).read_text()
    with pytest.raises(pt.PortalError, match="in the future"):
        pt.process_upload(store, client, "a.xlsx", _write(tmp_path, _real_company, date.today() + timedelta(days=30)).read_bytes(),
                          "vp@acme.com", cfg, write_summary=False)


def test_the_earlier_three_tab_workbook_still_loads(tmp_path, result):
    f = tmp_path / "old.xlsx"
    with pd.ExcelWriter(f, engine="openpyxl") as xw:
        for name in fe.CsvSource.FILES.values():
            pd.read_csv(fe.DEFAULT_DATA_DIR / name, dtype=str, keep_default_na=False).to_excel(
                xw, sheet_name=name.removesuffix(".csv"), index=False)
    bundle = _load(f)
    assert bundle.issues == [] and bundle.as_of is None
    r = fe.run_forecast(bundle, fe.ForecastConfig(as_of_date=AS_OF), tmp_path)
    assert r.kpis == result.kpis and r.products["product_id"].tolist() == ["PROD-1", "PROD-2", "PROD-3", "PROD-4"]
