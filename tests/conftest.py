"""Shared fixtures: the bundled sample data forecast as of the demo date."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import forecast_engine as fe  # noqa: E402

AS_OF = date(2026, 11, 21)


@pytest.fixture(scope="session")
def cfg() -> fe.ForecastConfig:
    return fe.ForecastConfig(as_of_date=AS_OF)


@pytest.fixture(scope="session")
def bundle(cfg) -> fe.InputBundle:
    return fe.load_all(fe.resolve_source(fe.DEFAULT_DATA_DIR), cfg)


@pytest.fixture(scope="session")
def result(bundle, cfg, tmp_path_factory) -> fe.ForecastResult:
    # A fresh output folder, so no earlier export changes the "What changed" baseline.
    return fe.run_forecast(bundle, cfg, tmp_path_factory.mktemp("out"))


@pytest.fixture(scope="session")
def products(result):
    return result.products.set_index("product_id")
