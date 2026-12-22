"""Groundedness guard: verify that every evidence quote actually appears in
the source record.

LLMs can hallucinate supporting evidence. Before any finding is shown to a
user, each quoted passage is checked against the part of the case file it
names (clinical note, chart, order or test results) word for word, ignoring
case and punctuation. A changed number, negation or word is never verified,
however similar it looks (see strictquote.py). Quotes that can't be verified are flagged in
the output rather than silently trusted — a human reviews them.

This check is pure Python (no API call), so it runs in offline mode too.
"""

from __future__ import annotations

import json

from .models import GroundednessReport, ReviewResult
from .strictquote import check_quote


FIELDS = ("clinical_note", "chart", "order", "test_results")


def field_text(case: dict, key: str) -> str:
    """One part of the case file as text. Structured parts are serialized with
    their characters kept as written: the default JSON escaping turned "≤",
    "°" or "José" into \\u escapes, so a verbatim quote containing them could
    never be verified."""
    value = case.get(key)
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def case_text(case: dict) -> str:
    """Every text-bearing field of the case file, as one source string."""
    return " ".join(field_text(case, k) for k in FIELDS if k in case)


def source_text(case: dict, source: str) -> str:
    """The part of the case file a quote says it came from. A quote that names
    a part we know is checked against that part only, so "evidence (order,
    verified)" really means the order says it. An unrecognized or missing source label cannot establish provenance."""
    if source in FIELDS and source in case:
        return field_text(case, source)
    return ""


def verify_quote(quote: str, haystack: str) -> bool:
    return check_quote(quote, haystack).ok


def apply_groundedness_guard(result: ReviewResult, case: dict) -> ReviewResult:
    """Mark every evidence quote as verified/unverified; attach a report."""
    whole = case_text(case)
    total, verified = 0, 0
    unverified: list[str] = []
    for finding in result.findings:
        for ev in finding.evidence:
            total += 1
            check = check_quote(ev.quote, source_text(case, ev.source))
            ev.verified = check.ok
            if check.ok:
                verified += 1
                continue
            reason = check.reason
            if ev.source not in FIELDS:
                reason = "unknown evidence source; choose a named record section"
            elif ev.source not in case or case[ev.source] is None:
                reason = f"named source {ev.source} is missing"
            elif check_quote(ev.quote, whole).ok:
                reason = f"not in the {ev.source}; it is elsewhere in the case file"
            unverified.append(f"[{finding.criterion_id}] ({reason}) “{ev.quote}”")
    result.groundedness = GroundednessReport(
        total_quotes=total, verified_quotes=verified, unverified_quotes=unverified
    )
    return result
