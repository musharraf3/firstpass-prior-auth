"""Groundedness guard: verify that every evidence quote actually appears in
the source record.

LLMs can hallucinate supporting evidence. Before any finding is shown to a
user, each quoted passage is checked against the case file word for word, ignoring
case and punctuation. A changed number, negation or word is never verified,
however similar it looks (see strictquote.py). Quotes that can't be verified are flagged in
the output rather than silently trusted — a human reviews them.

This check is pure Python (no API call), so it runs in offline mode too.
"""

from __future__ import annotations

import json

from .models import GroundednessReport, ReviewResult
from .strictquote import check_quote


def case_text(case: dict) -> str:
    """Every text-bearing field of the case file, as one source string."""
    parts: list[str] = [case.get("clinical_note", "")]
    for key in ("chart", "order", "test_results"):
        if key in case:
            parts.append(json.dumps(case[key]))
    return " ".join(parts)


def verify_quote(quote: str, haystack: str) -> bool:
    return check_quote(quote, haystack).ok


def apply_groundedness_guard(result: ReviewResult, case: dict) -> ReviewResult:
    """Mark every evidence quote as verified/unverified; attach a report."""
    haystack = case_text(case)
    total, verified = 0, 0
    unverified: list[str] = []
    for finding in result.findings:
        for ev in finding.evidence:
            total += 1
            check = check_quote(ev.quote, haystack)
            ev.verified = check.ok
            if check.ok:
                verified += 1
            else:
                unverified.append(f"[{finding.criterion_id}] ({check.reason}) “{ev.quote}”")
    result.groundedness = GroundednessReport(
        total_quotes=total, verified_quotes=verified, unverified_quotes=unverified
    )
    return result
