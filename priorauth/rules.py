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
    a dated test result in the case falls outside that window before the
    signed order, is dated after the order, or no test result carries a date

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


def _dates_in(text: str) -> list[date]:
    found = []
    for y, m, d in _ISO.findall(text):
        try:
            found.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    for m, d, y in _US.findall(text):
        try:
            found.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    return found


def date_window_problems(case: dict, max_age_days: int) -> list[str]:
    """Why the case's dated test results do not fit a window before the order.

    Every dated value in ``test_results`` must be on or before the order's
    signed date and no more than ``max_age_days`` before it. Returns an empty
    list when they all fit.
    """
    signed = _dates_in(str((case.get("order") or {}).get("signed_date", "")))
    if not signed:
        return ["the order has no signed date, so the test window cannot be checked"]
    order_day = signed[0]
    problems, dated = [], 0
    for name, value in sorted((case.get("test_results") or {}).items()):
        for day in _dates_in(str(value)):
            dated += 1
            age = (order_day - day).days
            if age < 0:
                problems.append(f"{name} is dated {day.isoformat()}, after the order")
            elif age > max_age_days:
                problems.append(
                    f"{name} is dated {day.isoformat()}, {age} days before the order "
                    f"(limit {max_age_days})"
                )
    if not dated:
        problems.append("no test result in the record carries a date")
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
    if case is not None:
        for f in result.findings:
            criterion = policy.criterion(f.criterion_id)
            if (criterion is None or criterion.max_age_days is None
                    or f.status != CriterionStatus.MET):
                continue
            problems = date_window_problems(case, criterion.max_age_days)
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
