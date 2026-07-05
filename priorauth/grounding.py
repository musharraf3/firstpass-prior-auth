"""Groundedness guard: verify that every evidence quote actually appears in
the source record.

LLMs can hallucinate supporting evidence. Before any finding is shown to a
user, each quoted passage is checked against the case file with normalized
matching plus a fuzzy fallback. Quotes that can't be verified are flagged in
the output rather than silently trusted — a human reviews them.

This check is pure Python (no API call), so it runs in offline mode too.
"""

from __future__ import annotations

import difflib
import json
import re

from .models import EvidenceQuote, GroundednessReport, ReviewResult

FUZZY_THRESHOLD = 0.85


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", re.sub(r"\s+", " ", text.lower())).strip()


def _case_text(case: dict) -> str:
    """Flatten every text-bearing field of the case file into one haystack."""
    parts: list[str] = [case.get("clinical_note", "")]
    for key in ("chart", "order", "test_results"):
        if key in case:
            parts.append(json.dumps(case[key]))
    return _normalize(" ".join(parts))


def verify_quote(quote: str, haystack_norm: str) -> bool:
    q = _normalize(quote)
    if not q:
        return False
    if q in haystack_norm:
        return True
    # Fuzzy fallback: slide a window of the quote's length across the haystack.
    words = haystack_norm.split()
    q_words = q.split()
    win = len(q_words)
    best = 0.0
    for i in range(0, max(1, len(words) - win + 1)):
        window = " ".join(words[i : i + win])
        best = max(best, difflib.SequenceMatcher(None, q, window).ratio())
        if best >= FUZZY_THRESHOLD:
            return True
    return False


def apply_groundedness_guard(result: ReviewResult, case: dict) -> ReviewResult:
    """Mark every evidence quote as verified/unverified; attach a report."""
    haystack = _case_text(case)
    total, verified = 0, 0
    unverified: list[str] = []
    for finding in result.findings:
        for ev in finding.evidence:
            total += 1
            ok = verify_quote(ev.quote, haystack)
            ev.verified = ok
            if ok:
                verified += 1
            else:
                unverified.append(f"[{finding.criterion_id}] “{ev.quote}”")
    result.groundedness = GroundednessReport(
        total_quotes=total, verified_quotes=verified, unverified_quotes=unverified
    )
    return result
