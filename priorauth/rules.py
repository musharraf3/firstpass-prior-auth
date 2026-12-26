"""Code checks on the model's review, applied after the groundedness guard.

The model reviews each criterion and recommends one of ready_to_submit,
gaps_found or unlikely_to_qualify. A "ready to submit" banner is the one a
busy clinic acts on without reading further, so it must never stand on a
review that code can see is incomplete. These rules only ever move the
recommendation toward more review, never toward submission:

  * a policy criterion the model did not review at all
  * a criterion the model marked not met or insufficient
  * a criterion marked met whose evidence could not be verified in the record
    (or that cites no evidence at all)

  * a time-limited criterion (``max_age_days`` in the policy) marked met when
    a named qualifying measurement falls outside that window before the
    signed order, is dated after the order, or lacks an unambiguous date

each make "ready_to_submit" become "gaps_found", with the reason recorded in
``review_notes``. Unknown or duplicate criterion identifiers also require review rather than
presenting a complete, unambiguous result. Pure Python, runs in offline and live mode.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from .models import CriterionStatus, Recommendation, ReviewResult
from .policies import Policy


_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def _dates_in(text: str) -> tuple[set[date], bool]:
    found = set()
    invalid = False
    for y, m, d in _ISO.findall(text):
        try:
            found.add(date(int(y), int(m), int(d)))
        except ValueError:
            invalid = True
    for m, d, y in _US.findall(text):
        try:
            found.add(date(int(y), int(m), int(d)))
        except ValueError:
            invalid = True
    return found, invalid


def date_window_problems(
    case: dict | None, max_age_days: int, qualifying_keys: list[str]
) -> list[str]:
    """Conservative synthetic-policy check; unrelated lab dates cannot qualify."""
    if not isinstance(case, dict):
        return ["case data is missing, so the test window cannot be checked"]
    order = case.get("order")
    tests = case.get("test_results")
    if not isinstance(order, dict) or not isinstance(tests, dict):
        return ["order or test results are missing or malformed"]
    signed, invalid = _dates_in(str(order.get("signed_date", "")))
    if invalid or len(signed) != 1:
        return ["the order has no unambiguous signed date, so the test window cannot be checked"]
    order_day = next(iter(signed))
    if not qualifying_keys:
        return ["no qualifying test fields are configured for the illustrative policy"]
    problems = []
    present = [key for key in sorted(set(qualifying_keys)) if key in tests]
    if not present:
        return ["no named qualifying test result is present"]
    for name in present:
        days, invalid = _dates_in(str(tests[name]))
        if invalid or len(days) != 1:
            problems.append(f"{name} has no unambiguous valid test date")
            continue
        day = next(iter(days))
        age = (order_day - day).days
        if age < 0:
            problems.append(f"{name} is dated {day.isoformat()}, after the order")
        elif age > max_age_days:
            problems.append(
                f"{name} is dated {day.isoformat()}, {age} days before the order "
                f"(limit {max_age_days})"
            )
    return problems


def apply_review_rules(
    result: ReviewResult, policy: Policy, case: dict | None = None
) -> ReviewResult:
    if result.model_recommendation is None:
        result.model_recommendation = result.recommendation.value
    notes: list[str] = []

    counts = Counter(f.criterion_id for f in result.findings)
    reviewed = set(counts)
    known = {c.id for c in policy.criteria}
    skipped = [c.id for c in policy.criteria if c.id not in reviewed]
    if skipped:
        notes.append(f"not reviewed by the model: {', '.join(skipped)}")
    unknown = sorted(reviewed - known)
    if unknown:
        notes.append(f"finding for a criterion this policy does not have: {', '.join(unknown)}")

    duplicates = sorted(cid for cid, count in counts.items() if count > 1)
    if duplicates:
        notes.append(f"duplicate criteria require reconciliation: {', '.join(duplicates)}")

    open_items = [f.criterion_id for f in result.findings
                  if f.criterion_id in known and f.status != CriterionStatus.MET]
    unbacked = [f.criterion_id for f in result.findings
                if f.criterion_id in known and f.status == CriterionStatus.MET
                and not any(ev.verified for ev in f.evidence)]
    if unbacked:
        notes.append("marked met with no evidence verified in the record: "
                     + ", ".join(unbacked))

    stale: list[str] = []
    for f in result.findings:
        criterion = policy.criterion(f.criterion_id)
        if (criterion is None or criterion.max_age_days is None
                or f.status != CriterionStatus.MET):
            continue
        problems = date_window_problems(case, criterion.max_age_days, criterion.qualifying_test_keys)
        if problems:
            stale.append(f.criterion_id)
            notes.append(f"{f.criterion_id} marked met but the test window fails: "
                         + "; ".join(problems))

    blockers = skipped or open_items or unbacked or unknown or duplicates or stale
    if result.recommendation == Recommendation.READY_TO_SUBMIT and blockers:
        reasons = []
        if skipped:
            reasons.append("criteria not reviewed")
        if open_items:
            reasons.append(f"criteria not met or insufficient: {', '.join(open_items)}")
        if unknown:
            reasons.append("unknown criteria")
        if duplicates:
            reasons.append("duplicate criteria")
        if unbacked:
            reasons.append("met criteria without verified evidence")
        if stale:
            reasons.append(f"test results outside the policy window: {', '.join(stale)}")
        result.recommendation = Recommendation.GAPS_FOUND
        notes.append("recommendation changed in code: ready_to_submit → gaps_found ("
                     + "; ".join(reasons) + ")")

    result.review_notes = notes
    return result
