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

each make "ready_to_submit" become "gaps_found", with the reason recorded in
``review_notes``. A finding for a criterion the policy does not have is noted
too. Pure Python, runs in offline and live mode.
"""

from __future__ import annotations

from .models import CriterionStatus, Recommendation, ReviewResult
from .policies import Policy


def apply_review_rules(result: ReviewResult, policy: Policy) -> ReviewResult:
    if result.model_recommendation is None:
        result.model_recommendation = result.recommendation.value
    notes: list[str] = []

    reviewed = {f.criterion_id for f in result.findings}
    known = {c.id for c in policy.criteria}
    skipped = [c.id for c in policy.criteria if c.id not in reviewed]
    if skipped:
        notes.append(f"not reviewed by the model: {', '.join(skipped)}")
    unknown = sorted(reviewed - known)
    if unknown:
        notes.append(f"finding for a criterion this policy does not have: {', '.join(unknown)}")

    open_items = [f.criterion_id for f in result.findings
                  if f.criterion_id in known and f.status != CriterionStatus.MET]
    unbacked = [f.criterion_id for f in result.findings
                if f.criterion_id in known and f.status == CriterionStatus.MET
                and not any(ev.verified for ev in f.evidence)]
    if unbacked:
        notes.append("marked met with no evidence verified in the record: "
                     + ", ".join(unbacked))

    blockers = skipped or open_items or unbacked
    if result.recommendation == Recommendation.READY_TO_SUBMIT and blockers:
        reasons = []
        if skipped:
            reasons.append("criteria not reviewed")
        if open_items:
            reasons.append(f"criteria not met or insufficient: {', '.join(open_items)}")
        if unbacked:
            reasons.append("met criteria without verified evidence")
        result.recommendation = Recommendation.GAPS_FOUND
        notes.append("recommendation changed in code: ready_to_submit → gaps_found ("
                     + "; ".join(reasons) + ")")

    result.review_notes = notes
    return result
