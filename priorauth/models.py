"""Typed schemas for structured review output.

Deliberately stdlib-only (dataclasses + enums) so the offline demo runs on a
bare Python install — no pip install required. Live mode adds `anthropic`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Optional


class CriterionStatus(str, Enum):
    MET = "met"
    NOT_MET = "not_met"
    INSUFFICIENT_DOCUMENTATION = "insufficient_documentation"


class Recommendation(str, Enum):
    READY_TO_SUBMIT = "ready_to_submit"
    GAPS_FOUND = "gaps_found"
    UNLIKELY_TO_QUALIFY = "unlikely_to_qualify"


@dataclass
class EvidenceQuote:
    """A verbatim quote from the source record supporting a finding."""

    quote: str
    source: str  # which part of the case file, e.g. "clinical_note"
    verified: Optional[bool] = None  # set by the groundedness guard

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "EvidenceQuote":
        return cls(quote=d["quote"], source=d.get("source", "clinical_note"),
                   verified=d.get("verified"))


@dataclass
class CriterionFinding:
    criterion_id: str
    status: CriterionStatus
    rationale: str
    evidence: list[EvidenceQuote] = field(default_factory=list)
    missing_documentation: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CriterionFinding":
        return cls(
            criterion_id=d["criterion_id"],
            status=CriterionStatus(d["status"]),
            rationale=d["rationale"],
            evidence=[EvidenceQuote.from_dict(e) for e in d.get("evidence", [])],
            missing_documentation=list(d.get("missing_documentation", [])),
        )


@dataclass
class GroundednessReport:
    total_quotes: int
    verified_quotes: int
    unverified_quotes: list[str] = field(default_factory=list)

    @property
    def rate(self) -> float:
        return self.verified_quotes / self.total_quotes if self.total_quotes else 1.0


@dataclass
class ReviewResult:
    case_id: str
    policy_id: str
    model: str
    mode: str  # "live" or "offline-cache"
    findings: list[CriterionFinding]
    recommendation: Recommendation
    summary: str
    missing_documentation: list[str] = field(default_factory=list)
    draft_letter: Optional[str] = None
    groundedness: Optional[GroundednessReport] = None
    # Set by rules.apply_review_rules: the model's own recommendation before
    # any change in code, and the reasons for any change.
    model_recommendation: Optional[str] = None
    review_notes: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ReviewResult":
        g = d.get("groundedness")
        return cls(
            case_id=d["case_id"],
            policy_id=d["policy_id"],
            model=d.get("model", "claude-fable-5"),
            mode=d.get("mode", "offline-cache"),
            findings=[CriterionFinding.from_dict(f) for f in d["findings"]],
            recommendation=Recommendation(d["recommendation"]),
            summary=d["summary"],
            missing_documentation=list(d.get("missing_documentation", [])),
            draft_letter=d.get("draft_letter"),
            groundedness=GroundednessReport(**g) if g else None,
            model_recommendation=d.get("model_recommendation"),
            review_notes=list(d.get("review_notes", [])),
        )

    def to_json(self, indent: int = 2) -> str:
        def encode(obj: Any) -> Any:
            if isinstance(obj, Enum):
                return obj.value
            raise TypeError(f"Not JSON serializable: {type(obj)}")

        return json.dumps(asdict(self), indent=indent, default=encode)
