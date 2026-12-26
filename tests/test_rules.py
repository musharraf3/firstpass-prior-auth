"""Tests for the code checks on the model's recommendation (priorauth/rules.py)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from priorauth.grounding import apply_groundedness_guard
from priorauth.models import (
    CriterionFinding,
    CriterionStatus,
    EvidenceQuote,
    Recommendation,
    ReviewResult,
)
from priorauth.policies import load_policy
from priorauth.rules import apply_review_rules

ROOT = Path(__file__).resolve().parent.parent
POLICY = load_policy("home-oxygen")
CLEAN_CASE = json.loads((ROOT / "examples/cases/case_01.json").read_text())
IDS = [c.id for c in POLICY.criteria]


def finding(cid, status=CriterionStatus.MET, verified=True, evidence=True):
    ev = [EvidenceQuote(quote="q", source="clinical_note", verified=verified)] if evidence else []
    return CriterionFinding(criterion_id=cid, status=status, rationale="r", evidence=ev,
                            missing_documentation=[])


def review(findings, rec=Recommendation.READY_TO_SUBMIT):
    return ReviewResult(case_id="t", policy_id=POLICY.id, model="m", mode="test",
                        findings=findings, recommendation=rec, summary="s")


class TestReadyNeedsACompleteReview(unittest.TestCase):
    def test_clean_review_stays_ready(self):
        r = apply_review_rules(review([finding(c) for c in IDS]), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.READY_TO_SUBMIT)
        self.assertEqual(r.review_notes, [])
        self.assertEqual(r.model_recommendation, "ready_to_submit")

    def test_skipped_criterion_blocks_ready(self):
        r = apply_review_rules(review([finding(c) for c in IDS[:-1]]), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertIn(f"not reviewed by the model: {IDS[-1]}", r.review_notes)
        self.assertEqual(r.model_recommendation, "ready_to_submit")

    def test_gap_criterion_blocks_ready(self):
        fs = [finding(c) for c in IDS]
        fs[0] = finding(IDS[0], CriterionStatus.INSUFFICIENT_DOCUMENTATION)
        r = apply_review_rules(review(fs), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertIn(IDS[0], r.review_notes[-1])

    def test_not_met_criterion_blocks_ready(self):
        fs = [finding(c) for c in IDS]
        fs[1] = finding(IDS[1], CriterionStatus.NOT_MET)
        r = apply_review_rules(review(fs), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)

    def test_met_with_only_unverified_evidence_blocks_ready(self):
        fs = [finding(c) for c in IDS]
        fs[2] = finding(IDS[2], verified=False)
        r = apply_review_rules(review(fs), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertTrue(any("no evidence verified" in n and IDS[2] in n
                            for n in r.review_notes))

    def test_met_with_no_evidence_blocks_ready(self):
        fs = [finding(c) for c in IDS]
        fs[3] = finding(IDS[3], evidence=False)
        r = apply_review_rules(review(fs), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)

    def test_one_verified_quote_is_enough(self):
        fs = [finding(c) for c in IDS]
        fs[0].evidence.append(EvidenceQuote(quote="q2", source="chart", verified=False))
        r = apply_review_rules(review(fs), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.READY_TO_SUBMIT)

    def test_unknown_criterion_blocks_ready(self):
        r = apply_review_rules(review([finding(c) for c in IDS] + [finding("XYZ-9")]), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertTrue(any("XYZ-9" in n for n in r.review_notes))

    def test_duplicate_known_criterion_blocks_ready(self):
        fs = [finding(c) for c in IDS] + [finding(IDS[0])]
        r = apply_review_rules(review(fs), POLICY, CLEAN_CASE)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertTrue(any("duplicate criteria" in note for note in r.review_notes))


class TestNeverMovesTowardSubmission(unittest.TestCase):
    def test_gaps_and_unlikely_are_left_alone(self):
        for rec in (Recommendation.GAPS_FOUND, Recommendation.UNLIKELY_TO_QUALIFY):
            with self.subTest(rec=rec):
                r = apply_review_rules(review([finding(c) for c in IDS], rec), POLICY, CLEAN_CASE)
                self.assertEqual(r.recommendation, rec)

    def test_round_trips_through_json(self):
        r = apply_review_rules(review([finding(c) for c in IDS[:-1]]), POLICY, CLEAN_CASE)
        back = ReviewResult.from_dict(json.loads(r.to_json()))
        self.assertEqual(back.review_notes, r.review_notes)
        self.assertEqual(back.model_recommendation, "ready_to_submit")


class TestRecordedReviews(unittest.TestCase):
    def test_no_recorded_review_is_changed(self):
        for path in sorted((ROOT / "examples" / "cases").glob("*.json")):
            case = json.loads(path.read_text(encoding="utf-8"))
            raw = json.loads((ROOT / "examples" / "outputs" / path.name)
                             .read_text(encoding="utf-8"))
            with self.subTest(case=case["case_id"]):
                r = apply_groundedness_guard(ReviewResult.from_dict(raw), case)
                r = apply_review_rules(r, load_policy(case["policy_id"]), case)
                self.assertEqual(r.recommendation.value, raw["recommendation"])
                self.assertFalse(any("changed in code" in n for n in r.review_notes))


def oxygen_case(tests, signed="2026-06-18"):
    return {"policy_id": "home-oxygen", "test_results": tests,
            "order": {"signed_date": signed}}


class TestTimeLimitedCriterion(unittest.TestCase):
    def all_met(self, case):
        return apply_review_rules(review([finding(c) for c in IDS]), POLICY, case)

    def test_policy_sets_a_thirty_day_window_on_the_test(self):
        self.assertEqual(POLICY.criterion("TEST-1").max_age_days, 30)

    def test_recent_tests_stay_ready(self):
        r = self.all_met(oxygen_case({"spo2_room_air_rest": "86% on 2026-05-19", "abg_pao2": "52 mmHg on 06/18/2026"}))
        self.assertEqual(r.recommendation, Recommendation.READY_TO_SUBMIT)

    def test_test_thirty_one_days_old_is_a_gap(self):
        r = self.all_met(oxygen_case({"spo2_room_air_rest": "86% on 2026-05-18"}))
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertTrue(any("31 days before the order" in n for n in r.review_notes))

    def test_test_after_the_order_is_a_gap(self):
        r = self.all_met(oxygen_case({"abg_pao2": "52 mmHg on 2026-06-19"}))
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)
        self.assertTrue(any("after the order" in n for n in r.review_notes))

    def test_undated_tests_or_order_are_gaps(self):
        for case in (oxygen_case({"spo2_room_air_rest": "86%"}), oxygen_case({"spo2_room_air_rest": "86% on 2026-06-18"}, "")):
            self.assertEqual(self.all_met(case).recommendation, Recommendation.GAPS_FOUND)

    def test_impossible_dates_hold_not_crash(self):
        r = self.all_met(oxygen_case({"spo2_room_air_rest": "86% on 2026-02-30", "abg_pao2": "52 mmHg on 2026-06-10"}))
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)

    def test_unrelated_lab_date_cannot_qualify(self):
        r = self.all_met(oxygen_case({"spo2_room_air_rest": "86%", "abg_pao2": "52 mmHg", "hematocrit": "44% on 2026-06-18"}))
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)

    def test_ambiguous_order_or_test_date_holds(self):
        for case in (oxygen_case({"spo2_room_air_rest": "86% on 2026-06-18 or 2026-06-17"}), oxygen_case({"spo2_room_air_rest": "86% on 2026-06-18"}, "2026-06-18 or 2026-06-19")):
            self.assertEqual(self.all_met(case).recommendation, Recommendation.GAPS_FOUND)

    def test_window_only_applies_to_met_findings(self):
        fs = [finding(c) for c in IDS if c != "TEST-1"]
        fs.append(finding("TEST-1", status=CriterionStatus.NOT_MET))
        r = apply_review_rules(review(fs, Recommendation.GAPS_FOUND), POLICY,
                               oxygen_case({"spo2_room_air_rest": "86% on 2025-01-01"}))
        self.assertFalse(any("test window" in n for n in r.review_notes))

    def test_without_a_case_the_rule_holds(self):
        r = apply_review_rules(review([finding(c) for c in IDS]), POLICY)
        self.assertEqual(r.recommendation, Recommendation.GAPS_FOUND)


if __name__ == "__main__":
    unittest.main()
