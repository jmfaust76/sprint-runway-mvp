"""Write the Claude summary the public demo shows for the bundled sample data (default scenario).

Run once after changing the sample data or the forecast logic:
    python scripts/write_demo_summary.py

Needs ANTHROPIC_API_KEY (environment or .env) and costs a few cents. The result goes to
data/sample_ai_summary.json, which the demo loads instead of calling Claude.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import ai_summary as ai  # noqa: E402
import forecast_engine as fe  # noqa: E402

DEMO_AS_OF = date(2026, 11, 21)   # must match DEFAULT_AS_OF in src/app.py


def main() -> int:
    cfg = fe.ForecastConfig(as_of_date=DEMO_AS_OF)
    bundle = fe.load_all(fe.resolve_source(fe.DEFAULT_DATA_DIR), cfg)
    result = fe.run_forecast(bundle, cfg, fe.DEFAULT_OUTPUT_DIR)
    try:
        summary = ai.write_summary(result)
    except ai.SummaryError as exc:
        print(f"Couldn't write the summary: {exc}")
        return 1
    if not summary.ok:
        print("Claude's draft failed the number check, so nothing was saved:")
        print("\n".join(f"  - {p}" for p in summary.problems))
        return 1
    ai.save_summary(summary, ai.DEMO_SUMMARY_PATH)
    print(f"Saved {ai.DEMO_SUMMARY_PATH.relative_to(fe.PROJECT_ROOT)}:\n\n{summary.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
