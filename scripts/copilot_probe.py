#!/usr/bin/env python3
"""Copilot Web probe, from a clone: `uv run python scripts/copilot_probe.py <step>`.

The probe lives in `harness/probe/copilot_probe.py`, so the installed `ai-harness login` can
run it too; this file only calls it. Usage and rules: that module and docs/runbook/copilot.md.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.probe.copilot_probe import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
