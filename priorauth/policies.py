"""Load coverage policy definitions from JSON.

Policies bundled with this repo are ILLUSTRATIVE, simplified from publicly
available Medicare coverage criteria. They are not authoritative and must
not be used for real coverage or clinical decisions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .safe_paths import scoped_file

POLICY_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


@dataclass
class Criterion:
    id: str
    requirement: str
    details: str = ""
    # When set, a "met" finding needs a dated, named qualifying measurement
    # within this many days before the signed order (checked in code).
    max_age_days: int | None = None
    qualifying_test_keys: list[str] = field(default_factory=list)


@dataclass
class Policy:
    id: str
    title: str
    source_note: str
    criteria: list[Criterion] = field(default_factory=list)

    def criterion(self, cid: str) -> Criterion | None:
        return next((c for c in self.criteria if c.id == cid), None)


def load_policy(policy_id: str) -> Policy:
    path = scoped_file(POLICY_DIR, f"{policy_id}.json")
    if not path.exists():
        available = ", ".join(p.stem for p in sorted(POLICY_DIR.glob("*.json")))
        raise FileNotFoundError(f"Unknown policy '{policy_id}'. Available: {available}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Policy(
        id=raw["id"],
        title=raw["title"],
        source_note=raw["source_note"],
        criteria=[Criterion(**c) for c in raw["criteria"]],
    )


def list_policies() -> list[Policy]:
    return [load_policy(p.stem) for p in sorted(POLICY_DIR.glob("*.json"))]
