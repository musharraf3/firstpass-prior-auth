"""Offline demo mode.

Loads review outputs that were pre-generated with Claude Fable 5 and bundled
in examples/outputs/, so the full experience works with no API key and no
cost. The groundedness guard and the code checks on the recommendation still
run live in Python — every evidence quote is re-verified against the case file
on your machine, every time.
"""

from __future__ import annotations

import json
from pathlib import Path

from .safe_paths import scoped_file

from .grounding import apply_groundedness_guard
from .models import ReviewResult
from .policies import load_policy
from .rules import apply_review_rules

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
    result = apply_groundedness_guard(result, case)
    return apply_review_rules(result, load_policy(case["policy_id"]), case)
