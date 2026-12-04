"""Build templates/sprintrunway_inputs.xlsx, the blank input template (with its locked Example tab).

Run from the project folder:
    python scripts/build_input_workbook.py

The layout lives in src/workbook.py, which the app also uses for the "filled-in example" download,
so the template always matches what the engine reads.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import workbook  # noqa: E402

OUT = ROOT / "templates" / "sprintrunway_inputs.xlsx"

if __name__ == "__main__":
    OUT.write_bytes(workbook.blank_template())
    print(f"Wrote {OUT.relative_to(ROOT)}")
