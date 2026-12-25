"""Eval harness for FirstPass.

Scores model review outputs against human-authored gold labels:
  * criterion-level status accuracy (met / not_met / insufficient_documentation)
  * per-status precision & recall
  * overall recommendation accuracy
  * groundedness: share of evidence quotes verified verbatim in the source

Usage:
  python evals/run_evals.py            # score bundled offline outputs (no API key needed)
  python evals/run_evals.py --live     # regenerate outputs with the API first, then score
  python evals/run_evals.py --check    # fail if the bundled outputs no longer reproduce
                                       # evals/results.md (CI runs this)

Writes evals/results.md and prints a summary. Exit code 1 if any case fails to load.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from priorauth.safe_paths import scoped_file  # noqa: E402

from priorauth.grounding import apply_groundedness_guard  # noqa: E402
from priorauth.models import ReviewResult  # noqa: E402
from priorauth.policies import load_policy  # noqa: E402
from priorauth.rules import apply_review_rules  # noqa: E402

CASES = ROOT / "examples" / "cases"
OUTPUTS = ROOT / "examples" / "outputs"
GOLD = json.loads((ROOT / "evals" / "gold_labels.json").read_text(encoding="utf-8"))
STATUSES = ["met", "not_met", "insufficient_documentation"]


def load_result(case: dict, live: bool) -> ReviewResult:
    if live:
        from priorauth.agent import run_live_review

        return run_live_review(case, load_policy(case["policy_id"]))
    result = ReviewResult.from_dict(
        json.loads((scoped_file(OUTPUTS, f"{case['case_id']}.json")).read_text(encoding="utf-8"))
    )
    result = apply_groundedness_guard(result, case)
    return apply_review_rules(result, load_policy(case['policy_id']), case)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Regenerate outputs via API")
    parser.add_argument("--check", action="store_true",
                        help="Do not write results.md; exit 1 if it would change "
                             "(the Generated date aside)")
    args = parser.parse_args()

    rows, rec_correct = [], 0
    crit_total = crit_correct = 0
    confusion: Counter[tuple[str, str]] = Counter()  # (gold, predicted)
    quotes_total = quotes_verified = 0
    mode = None

    case_files = sorted(CASES.glob("*.json"))
    for path in case_files:
        case = json.loads(path.read_text(encoding="utf-8"))
        cid = case["case_id"]
        result = load_result(case, args.live)
        mode = result.mode
        gold = GOLD[cid]

        n_ok = 0
        for f in result.findings:
            g = gold["criteria"].get(f.criterion_id)
            if g is None:
                continue
            crit_total += 1
            confusion[(g, f.status.value)] += 1
            if f.status.value == g:
                crit_correct += 1
                n_ok += 1

        # Keep raw model recommendation separate from code-overridden review status.
        rec_ok = (result.model_recommendation or result.recommendation.value) == gold["recommendation"]
        rec_correct += rec_ok

        g_report = result.groundedness
        quotes_total += g_report.total_quotes
        quotes_verified += g_report.verified_quotes

        rows.append(
            f"| {cid} | {case['policy_id']} | {n_ok}/{len(gold['criteria'])} "
            f"| {'yes' if rec_ok else '**NO**'} "
            f"| {g_report.verified_quotes}/{g_report.total_quotes} |"
        )
        print(
            f"{cid}: criteria {n_ok}/{len(gold['criteria'])}, "
            f"recommendation {'OK' if rec_ok else 'MISS'}, "
            f"grounded {g_report.verified_quotes}/{g_report.total_quotes}"
        )

    n_cases = len(case_files)
    crit_acc = crit_correct / crit_total
    ground_rate = quotes_verified / quotes_total if quotes_total else 1.0

    # Per-status precision / recall
    pr_rows = []
    for s in STATUSES:
        tp = confusion[(s, s)]
        pred = sum(v for (g, p), v in confusion.items() if p == s)
        act = sum(v for (g, p), v in confusion.items() if g == s)
        prec = tp / pred if pred else float("nan")
        rec = tp / act if act else float("nan")
        pr_rows.append(f"| {s} | {act} | {prec:.0%} | {rec:.0%} |")

    md = f"""# Eval results

Generated {date.today().isoformat()} · mode: `{mode}` · model: `claude-fable-5`

> Offline mode scores the review outputs bundled in `examples/outputs/`
> (pre-generated with Claude Fable 5). Run with `--live` and an API key to
> regenerate outputs and re-score. The groundedness check always runs live.

## Headline metrics

| Metric | Result |
|---|---|
| Criterion-level status accuracy | **{crit_correct}/{crit_total} ({crit_acc:.1%})** |
| Overall recommendation accuracy | **{rec_correct}/{n_cases}** |
| Evidence groundedness (quotes verified verbatim in source) | **{quotes_verified}/{quotes_total} ({ground_rate:.1%})** |

Unverified quotes are not silently dropped — they are flagged for human review
in the CLI output.

## Per-status precision / recall

| Status | Gold count | Precision | Recall |
|---|---|---|---|
{chr(10).join(pr_rows)}

## Per-case breakdown

| Case | Policy | Criteria correct | Recommendation correct | Quotes grounded |
|---|---|---|---|---|
{chr(10).join(rows)}

## Error analysis

Disagreements with gold labels are cases where the model judged a criterion
"met" on thin evidence (e.g., inferring "alternatives tried" from a medication
list alone) or was over-conservative (marking scheduled patient education as
insufficient). Both error types are visible, quoted, and cheap for a human
reviewer to catch — which is the design goal: draft fast, verify everything.
"""
    results_path = ROOT / "evals" / "results.md"
    if args.check:
        def body(text: str) -> list[str]:
            return [ln for ln in text.splitlines() if not ln.startswith("Generated ")]
        old_lines, new_lines = body(results_path.read_text(encoding="utf-8")), body(md)
        if old_lines != new_lines:
            print("The bundled outputs no longer reproduce evals/results.md:", file=sys.stderr)
            for ln in new_lines:
                if ln not in old_lines:
                    print(f"  + {ln}", file=sys.stderr)
            for ln in old_lines:
                if ln not in new_lines:
                    print(f"  - {ln}", file=sys.stderr)
            return 1
        print("OK: the bundled outputs reproduce evals/results.md")
        return 0
    results_path.write_text(md, encoding="utf-8")
    print(
        f"\nTOTAL: criteria {crit_correct}/{crit_total} ({crit_acc:.1%}) | "
        f"recommendations {rec_correct}/{n_cases} | "
        f"groundedness {quotes_verified}/{quotes_total} ({ground_rate:.1%})"
    )
    print("Wrote evals/results.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
