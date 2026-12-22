"""Tests for the groundedness guard (priorauth/grounding.py)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from priorauth.grounding import apply_groundedness_guard, case_text, source_text
from priorauth.models import (
    CriterionFinding,
    CriterionStatus,
    EvidenceQuote,
    Recommendation,
    ReviewResult,
)

ROOT = Path(__file__).resolve().parent.parent

CASE = {
    "case_id": "t",
    "clinical_note": "Patient reports dyspnea on exertion. Seen by Dr. José Núñez today.",
    "chart": {"vitals": "Resting SpO2 ≤ 88% on room air, temp 37.5°C"},
    "order": {"item": "home oxygen concentrator", "flow": "2 L/min continuous"},
    "test_results": [{"test": "ABG", "result": "PaO2 54 mmHg"}],
}


def guard(*quotes):
    ev = [EvidenceQuote(quote=q, source=src) for src, q in quotes]
    f = CriterionFinding(criterion_id="C-1", status=CriterionStatus.MET, rationale="r",
                         evidence=ev, missing_documentation=[])
    r = ReviewResult(case_id="t", policy_id="p", model="m", mode="test", findings=[f],
                     recommendation=Recommendation.READY_TO_SUBMIT, summary="s")
    return apply_groundedness_guard(r, CASE)


class TestGuard(unittest.TestCase):
    def test_verbatim_note_quote(self):
        r = guard(("clinical_note", "Patient reports dyspnea on exertion"))
        self.assertTrue(r.findings[0].evidence[0].verified)

    def test_changed_word_in_note(self):
        r = guard(("clinical_note", "Patient denies dyspnea on exertion"))
        self.assertFalse(r.findings[0].evidence[0].verified)

    def test_chart_quote_with_symbols_and_accents(self):
        # Before: chart, order and test results were serialized with JSON's
        # default ASCII escaping, so "≤", "°" and accented names in them could
        # never match a verbatim quote.
        r = guard(("chart", "Resting SpO2 ≤ 88% on room air"), ("chart", "temp 37.5°C"))
        self.assertEqual([e.verified for e in r.findings[0].evidence], [True, True])
        self.assertIn("≤", case_text(CASE))

    def test_changed_operator_in_chart(self):
        r = guard(("chart", "Resting SpO2 < 88% on room air"))
        self.assertFalse(r.findings[0].evidence[0].verified)

    def test_accented_name_in_note(self):
        r = guard(("clinical_note", "Seen by Dr. José Núñez today"))
        self.assertTrue(r.findings[0].evidence[0].verified)

    def test_quote_must_be_in_the_part_it_names(self):
        # Before: every quote was checked against the whole case file, so a
        # note quote labelled as coming from the order showed as verified.
        r = guard(("order", "Patient reports dyspnea on exertion"))
        self.assertFalse(r.findings[0].evidence[0].verified)
        self.assertIn("not in the order", r.groundedness.unverified_quotes[0])

    def test_order_and_test_results(self):
        r = guard(("order", "2 L/min continuous"), ("test_results", "PaO2 54 mmHg"))
        self.assertEqual([e.verified for e in r.findings[0].evidence], [True, True])

    def test_unknown_source_label_requires_review(self):
        self.assertEqual(source_text(CASE, "encounter"), "")
        r = guard(("encounter", "PaO2 54 mmHg"))
        self.assertFalse(r.findings[0].evidence[0].verified)
        self.assertIn("unknown evidence source", r.groundedness.unverified_quotes[0])

    def test_named_but_absent_source_requires_review(self):
        self.assertEqual(source_text({"clinical_note": "home oxygen concentrator"}, "order"), "")
        r = guard(("order", "Patient reports dyspnea on exertion"))
        self.assertFalse(r.findings[0].evidence[0].verified)

    def test_report_counts(self):
        r = guard(("clinical_note", "Patient reports dyspnea on exertion"),
                  ("clinical_note", "never written"))
        g = r.groundedness
        self.assertEqual((g.verified_quotes, g.total_quotes, len(g.unverified_quotes)), (1, 2, 1))


class TestRecordedReviews(unittest.TestCase):
    def test_recorded_quote_counts_are_unchanged(self):
        total = verified = 0
        for path in sorted((ROOT / "examples" / "cases").glob("*.json")):
            case = json.loads(path.read_text(encoding="utf-8"))
            raw = json.loads((ROOT / "examples" / "outputs" / path.name)
                             .read_text(encoding="utf-8"))
            g = apply_groundedness_guard(ReviewResult.from_dict(raw), case).groundedness
            total += g.total_quotes
            verified += g.verified_quotes
        self.assertEqual((verified, total), (35, 36))


if __name__ == "__main__":
    unittest.main()
