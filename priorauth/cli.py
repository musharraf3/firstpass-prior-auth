"""Command-line interface.

Usage:
  python -m priorauth review --case examples/cases/case_01.json [--offline]
  python -m priorauth list-cases
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .models import CriterionStatus, Recommendation, ReviewResult
from .policies import load_policy

CASE_DIR = Path(__file__).resolve().parent.parent / "examples" / "cases"

STATUS_ICON = {
    CriterionStatus.MET: "  [MET]  ",
    CriterionStatus.NOT_MET: "[NOT MET]",
    CriterionStatus.INSUFFICIENT_DOCUMENTATION: "  [GAP]  ",
}
REC_BANNER = {
    Recommendation.READY_TO_SUBMIT: ">> READY FOR CLINICIAN REVIEW — no code-detected documentation gaps.",
    Recommendation.GAPS_FOUND: ">> GAPS FOUND — fix the items below before submitting.",
    Recommendation.UNLIKELY_TO_QUALIFY: ">> UNLIKELY TO QUALIFY — criteria not met per current records. Clinician review advised.",
}


def _print_result(result: ReviewResult, policy) -> None:
    line = "=" * 72
    print(line)
    print(f"FirstPass review — {result.case_id}  |  policy: {policy.title}")
    print(f"model: {result.model}  |  mode: {result.mode}")
    print(line)
    for f in result.findings:
        crit = policy.criterion(f.criterion_id)
        req = crit.requirement if crit else "?"
        print(f"{STATUS_ICON[f.status]} {f.criterion_id}: {req}")
        print(f"          {f.rationale}")
        for ev in f.evidence:
            mark = "verified" if ev.verified else "!! COULD NOT VERIFY QUOTE IN SOURCE !!"
            print(f"          evidence ({ev.source}, {mark}): “{ev.quote}”")
        for m in f.missing_documentation:
            print(f"          needs: {m}")
        print()
    print(REC_BANNER[result.recommendation])
    for note in result.review_notes:
        print(f"   code check: {note}")
    print(f"\nSummary: {result.summary}")
    if result.missing_documentation:
        print("\nTo-do before submission:")
        for m in result.missing_documentation:
            print(f"  * {m}")
    if result.groundedness:
        g = result.groundedness
        print(
            f"\nGroundedness guard: {g.verified_quotes}/{g.total_quotes} evidence "
            f"quotes verified against the source record."
        )
        for u in g.unverified_quotes:
            print(f"  ! flagged for human review: {u}")
    if result.draft_letter:
        print("\n" + "-" * 72)
        print("DRAFT medical-necessity letter (clinician must review, edit, sign):")
        print("-" * 72)
        print(result.draft_letter)
    print(line)
    print("FirstPass reviews documentation only. It does not make coverage or")
    print("clinical decisions. All bundled data is synthetic.")


def cmd_review(args: argparse.Namespace) -> int:
    case = json.loads(Path(args.case).read_text(encoding="utf-8"))
    policy = load_policy(case["policy_id"])

    offline = not args.live

    if offline:
        from .offline import run_offline_review

        result = run_offline_review(case)
    else:
        from .agent import run_live_review

        result = run_live_review(case, policy)

    if args.json:
        print(result.to_json())
    else:
        _print_result(result, policy)
    return 0


def cmd_list_cases(_: argparse.Namespace) -> int:
    for path in sorted(CASE_DIR.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        print(path.name)
        print(f"   policy: {case['policy_id']}  |  {case.get('one_liner', '')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="priorauth", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_review = sub.add_parser("review", help="Review a case file against its policy")
    p_review.add_argument("--case", required=True, help="Path to a case JSON file")
    mode = p_review.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="Use bundled results (default)")
    mode.add_argument("--live", action="store_true", help="Explicitly send case data to Anthropic; use synthetic data only")
    p_review.add_argument("--json", action="store_true", help="Print raw JSON result")
    p_review.set_defaults(func=cmd_review)

    p_list = sub.add_parser("list-cases", help="List bundled example cases")
    p_list.set_defaults(func=cmd_list_cases)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
