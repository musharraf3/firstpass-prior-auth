"""Live review pipeline built on Claude Fable 5.

Two-step agentic flow:
  1. Criterion-by-criterion review with verbatim evidence extraction.
  2. Medical-necessity letter draft (only when documentation supports one).
Then a code-level groundedness guard verifies every quote (see grounding.py).

Requires ANTHROPIC_API_KEY. Without one, use offline mode (offline.py).
"""

from __future__ import annotations

import json
import os
import re

from . import MODEL
from .grounding import apply_groundedness_guard
from .models import CriterionFinding, Recommendation, ReviewResult
from .policies import Policy
from .rules import apply_review_rules

SYSTEM_PROMPT = """You are a prior-authorization documentation reviewer assisting a \
clinic's staff BEFORE they submit a request to a payer. You review whether the \
submitted case file documents each coverage criterion. You do NOT make coverage \
decisions, you do NOT advise misrepresenting anything, and you never invent facts.

Rules:
- For each criterion, decide: "met", "not_met", or "insufficient_documentation".
  * met: the file clearly documents it.
  * not_met: the file clearly documents the opposite (e.g., a disqualifying value).
  * insufficient_documentation: the file is silent, vague, or missing the artifact.
- Every "met" or "not_met" judgment must include 1-3 EXACT verbatim quotes from the
  case file as evidence. Copy characters exactly — quotes are machine-verified.
- For gaps, name the precise document or value that would resolve the criterion.
- Be conservative: when in doubt, prefer "insufficient_documentation".

Respond with ONLY a JSON object, no prose, matching:
{
  "findings": [{"criterion_id": str, "status": str, "rationale": str,
                "evidence": [{"quote": str, "source": str}],
                "missing_documentation": [str]}],
  "recommendation": "ready_to_submit" | "gaps_found" | "unlikely_to_qualify",
  "summary": str,
  "missing_documentation": [str]
}"""

LETTER_PROMPT = """Draft a concise medical-necessity letter (under 250 words) a clinician \
could review, edit, and sign. Ground every clinical statement in the reviewed findings — \
do not add facts. Use placeholder [PROVIDER NAME] / [NPI] for signature fields. \
Plain text only."""


def _client():
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "The 'anthropic' package is required for live mode: pip install anthropic"
        ) from e
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Run with --offline for the demo mode."
        )
    return anthropic.Anthropic()


def _extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    return json.loads(text)


def _review_user_prompt(policy: Policy, case: dict) -> str:
    criteria = "\n".join(
        f"- {c.id}: {c.requirement}" + (f" ({c.details})" if c.details else "")
        for c in policy.criteria
    )
    return (
        f"POLICY: {policy.title}\n{policy.source_note}\n\nCRITERIA:\n{criteria}\n\n"
        f"CASE FILE (synthetic):\n{json.dumps(case, indent=2)}"
    )


def run_live_review(case: dict, policy: Policy) -> ReviewResult:
    client = _client()

    msg = client.messages.create(
        model=MODEL,
        max_tokens=4000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _review_user_prompt(policy, case)}],
    )
    raw = _extract_json(msg.content[0].text)

    result = ReviewResult(
        case_id=case["case_id"],
        policy_id=policy.id,
        model=MODEL,
        mode="live",
        findings=[CriterionFinding.from_dict(f) for f in raw["findings"]],
        recommendation=Recommendation(raw["recommendation"]),
        summary=raw["summary"],
        missing_documentation=raw.get("missing_documentation", []),
    )

    if result.recommendation != Recommendation.UNLIKELY_TO_QUALIFY:
        letter_msg = client.messages.create(
            model=MODEL,
            max_tokens=1200,
            system=LETTER_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Findings:\n{result.to_json()}\n\n"
                        f"Case file:\n{json.dumps(case, indent=2)}"
                    ),
                }
            ],
        )
        result.draft_letter = letter_msg.content[0].text.strip()

    result = apply_groundedness_guard(result, case)
    return apply_review_rules(result, policy, case)
