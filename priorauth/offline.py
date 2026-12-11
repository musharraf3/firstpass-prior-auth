"""Offline demo mode.

Loads review outputs that were pre-generated with Claude Fable 5 and bundled
in examples/outputs/, so the full experience works with no API key and no
cost. The groundedness guard still runs live in Python — it re-verifies every
evidence quote against the case file on your machine, every time.
"""

from __future__ import annotations

import json
from pathlib import Path

from .safe_paths import scoped_file

from .grounding import apply_groundedness_guard
from .models import ReviewResult

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "examples" / "outputs"


def run_offline_review(case: dict) -> ReviewResult:
    path = scoped_file(OUTPUT_DIR, f"{case['case_id']}.json")
    if not path.exists():
        raise FileNotFoundError(
            f"No cached output for '{case['case_id']}'. Offline mode covers the "
            f"bundled example cases; use --live with ANTHROPIC_API_KEY for new cases."
        )
    result = ReviewResult.from_dict(json.loads(path.read_text(encoding="utf-8")))
    result.mode = "offline-cache"
    return apply_groundedness_guard(result, case)
