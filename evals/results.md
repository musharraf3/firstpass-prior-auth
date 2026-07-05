# Eval results

Generated 2026-07-04 · mode: `offline-cache` · model: `claude-fable-5`

> Offline mode scores the review outputs bundled in `examples/outputs/`
> (pre-generated with Claude Fable 5). Run with `--live` and an API key to
> regenerate outputs and re-score. The groundedness check always runs live.

## Headline metrics

| Metric | Result |
|---|---|
| Criterion-level status accuracy | **28/30 (93.3%)** |
| Overall recommendation accuracy | **6/6** |
| Evidence groundedness (quotes verified verbatim in source) | **35/36 (97.2%)** |

Unverified quotes are not silently dropped — they are flagged for human review
in the CLI output.

## Per-status precision / recall

| Status | Gold count | Precision | Recall |
|---|---|---|---|
| met | 19 | 95% | 95% |
| not_met | 5 | 100% | 100% |
| insufficient_documentation | 6 | 83% | 83% |

## Per-case breakdown

| Case | Policy | Criteria correct | Recommendation correct | Quotes grounded |
|---|---|---|---|---|
| case_01 | home-oxygen | 5/5 | yes | 7/7 |
| case_02 | home-oxygen | 5/5 | yes | 4/5 |
| case_03 | home-oxygen | 4/5 | yes | 7/7 |
| case_04 | cpap-osa | 5/5 | yes | 5/5 |
| case_05 | cpap-osa | 4/5 | yes | 8/8 |
| case_06 | cpap-osa | 5/5 | yes | 4/4 |

## Error analysis

Disagreements with gold labels are cases where the model judged a criterion
"met" on thin evidence (e.g., inferring "alternatives tried" from a medication
list alone) or was over-conservative (marking scheduled patient education as
insufficient). Both error types are visible, quoted, and cheap for a human
reviewer to catch — which is the design goal: draft fast, verify everything.
