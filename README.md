# FirstPass — get prior authorizations right the first time

**An AI documentation copilot that reviews prior-auth requests *before* they're submitted — so patients aren't stuck waiting on preventable denials.**

Built with Claude (`claude-fable-5`) · Python 3.10+ · Zero dependencies for the demo · MIT license

---

## The problem

Prior authorization is one of the most painful bottlenecks in US healthcare:

- **95%** of physicians say prior auth delays access to necessary care, and **26%** report it led to a serious adverse event for a patient — hospitalization, permanent impairment, or death ([2025 AMA survey](https://www.ama-assn.org/system/files/prior-authorization-survey.pdf))
- **79%** report patients abandoning treatment because of prior-auth friction ([AMA](https://www.ama-assn.org/press-center/ama-press-releases/ama-survey-prior-authorization-reform-pledge-falls-short-physicians))
- A large share of denials aren't about eligibility at all — they're about **incomplete or missing documentation** that gets discovered only after submission, restarting the clock on a sick patient

Starting January 2026, [CMS-0057-F](https://www.cms.gov/newsroom/fact-sheets/cms-interoperability-prior-authorization-final-rule-cms-0057-f) requires payers to decide expedited requests in 72 hours, give specific denial reasons, and stand up Prior Authorization APIs by 2027. The industry is building faster *pipes*. FirstPass attacks the other half of the problem: **the quality of what goes into the pipe.**

## What it does

Give FirstPass a case file (chart + clinical note + order) and a coverage policy. It:

1. **Reviews every coverage criterion** — met / not met / insufficient documentation — with verbatim evidence quotes from the record
2. **Runs a groundedness guard**: every quote is re-verified *in code* against its named record section (note, chart, order or test results); unknown or missing sections require review; symbols such as ≤ and ° are kept as written; anything the model can't back up verbatim is flagged for human review, not silently trusted
3. **Checks the recommendation in code**: "ready to submit" never stands if a criterion was skipped, duplicated, unknown, marked not met or insufficient, marked met without a quote the guard could verify, or marked met when the policy sets a time window (home oxygen: qualifying test within 30 days before the order) and a named qualifying measurement falls outside it, is dated after the order, or lacks an unambiguous valid date (unrelated lab dates cannot qualify); it becomes "gaps found" and the CLI shows why; a clean check still means clinician review, not clinical readiness (`priorauth/rules.py`)
4. **Lists the exact missing documents** that would otherwise become a denial
5. **Drafts the medical-necessity letter** for the clinician to review, edit, and sign

## What it deliberately does NOT do

- ❌ It does **not** make coverage or approve/deny decisions — it reviews documentation completeness for the *submitting* provider
- ❌ It does **not** give medical advice or replace clinical judgment — every output is a draft for a human
- ❌ It does **not** help misrepresent anything — when a case doesn't qualify (see `case_06`), it says so and defers to the clinician

## 60-second demo — no API key, no pip install

```bash
git clone https://github.com/musharraf3/firstpass-prior-auth.git
cd firstpass-prior-auth
python3 -m priorauth review --case examples/cases/case_02.json --offline
```

Offline mode replays bundled outputs pre-generated with Claude Fable 5, and the groundedness guard still runs live on your machine. Sample output:

```text
  [GAP]   HYPOX-1: Qualifying hypoxemia documented at rest on room air
          The note mentions low saturation but records no actual value. ...
          evidence (clinical_note, verified): "Nurse noted low oxygen saturation at check-in"
          needs: Room-air resting SpO2 or ABG PaO2 value, with date and conditions

  [MET]   DX-1: Documented diagnosis of a chronic lung disease or hypoxemia-related condition
          evidence (clinical_note, verified): "79M with COPD presents for follow-up"
          evidence (clinical_note, !! COULD NOT VERIFY QUOTE IN SOURCE !!):
              "chronic obstructive pulmonary disease confirmed on spirometry"

>> GAPS FOUND — fix the items below before submitting.

Groundedness guard: 4/5 evidence quotes verified against the source record.
  ! flagged for human review: [DX-1] (not_found) “chronic obstructive pulmonary disease confirmed on spirometry”
```

That flagged quote is the guard doing its job: the model expanded "COPD" into a claim about spirometry that isn't in the record — caught in code, surfaced to the human.

Live mode (real API calls with `claude-fable-5`): Requires explicit `--live`; send synthetic data only.

```bash
pip install anthropic
export ANTHROPIC_API_KEY=sk-ant-...
python3 -m priorauth review --case examples/cases/case_01.json --live
```

## How it works

```mermaid
flowchart LR
    A[Case file<br/>chart + note + order] --> C
    B[Coverage policy<br/>criteria JSON] --> C
    C[Claude Fable 5<br/>criterion-by-criterion review<br/>+ verbatim evidence] --> D
    D[Groundedness guard<br/>code-level quote verification] --> E
    C --> F[Draft medical-necessity letter]
    E --> G[Gap report:<br/>met / not met / missing docs]
    F --> H
    G --> H[Human reviews,<br/>fixes gaps, signs, submits]
```

Design choices that matter in production:

- **Structured outputs, typed end to end** — the model returns JSON validated into typed dataclasses; no free-text parsing downstream
- **Trust but verify** — LLM evidence is only as good as its grounding, so verification is deterministic code, not another model call
- **Conservative by instruction** — when in doubt, the model is prompted to say "insufficient documentation" rather than guess
- **Offline reproducibility** — bundled fixtures make the demo and the eval suite runnable by anyone, instantly, for free

## Evals

Every claim above is measured, not vibes. Six synthetic cases (clean approvals, missing-documentation traps, borderline values, and a does-not-qualify case) with human-authored gold labels at the criterion level:

| Metric | Result |
|---|---|
| Criterion-level status accuracy | **28/30 (93.3%)** |
| Overall recommendation accuracy | **6/6** |
| Evidence groundedness (verbatim-verified quotes) | **35/36 (97.2%)** |

```bash
python3 evals/run_evals.py          # score bundled outputs (free)
python3 evals/run_evals.py --live   # regenerate with the API, then score
```

Full breakdown and error analysis: [`evals/results.md`](evals/results.md). The two criterion-level misses are instructive — one "met" on thin evidence, one over-conservative call — both visible and quoted, which is the point: **draft fast, verify everything.**

## The quote guard, tested against edited evidence

Every quote the model cites is now checked token for token against its source.
Case, spacing and punctuation are ignored, except where they carry meaning: the
sign on a number or an amount (`-$50` is not `$50`), a currency symbol, an
amount in parentheses, a decimal point, a decimal comma, the separator inside
a range, fraction, ratio or time (`10-20`, `1/2`, `120/80` and `10:30` never
pass as `10 20` or `12`), a percent sign, comparison operators
such as `<`, `>=` and `!=`, any other math symbol such as `≈`, and sentence
breaks, so two fragments of the source cannot be joined into one claim. Leading
decimals and spaced percentages retain their value (`.5` is `0.5`, not `5`),
and a quote cannot crop a numeric comparison or rate qualifier at its edge. The
only other tolerance is an explicit list of British and American spellings
(authorisation / authorization), with no similarity threshold, so "eligible"
never passes for "ineligible". A quote is not verified when a negation comes
anywhere earlier in its clause with no "but" or "however" in between ("cover
dental implants" out of "The plan does not, under the terms of this policy,
cover dental implants"). That marks some ambiguous quotes unverified on
purpose; a reviewer still sees them. The earlier guard accepted any passage
that was at least 85% similar, which is how "within 30 days" can pass for
"within 14 days" and "is covered" for "is not covered".

`python evals/guard_eval.py` takes the 36 real quotes in the recorded
model outputs, makes one meaning-changing edit to each (a changed number, a flipped sign,
an added comparison, an added or dropped "not", a swapped key word, an un- or
in- prefix, a credit sign on an amount, an added math symbol, or a quote cut off
just after a "not") and counts what each guard would still show as verified. It
also lifts passages from the sources that a careless model could cite: from
four to eight words after a negation, across a sentence break with the break
dropped, and around a range, fraction or date with its separator dropped. No API key needed; results are in
[`evals/guard_results.md`](evals/guard_results.md).

| | Old guard | Strict check |
|---|---|---|
| Real quotes verified | 35 of 36 | 35 of 36 |
| Edited or lifted quotes shown as verified | 175 of 175 | 0 of 175 |

When a quote fails, the reviewer sees why: a number differs, a comparison
differs, a negation differs, the wording differs, the quote joins two sentences,
or it sits inside a negated clause.

## Project structure

```
priorauth/          # package: agent (live), offline mode, grounding guard, CLI
data/policies/      # illustrative coverage policies (simplified from public Medicare criteria)
examples/cases/     # 6 synthetic patient cases — no real patient data anywhere
examples/outputs/   # pre-generated Fable 5 reviews for offline mode
evals/              # gold labels + eval harness + results
```

## Roadmap

- FHIR R4 input (DocumentReference/Bundle) to align with CMS-0057-F Prior Authorization APIs
- Policy ingestion: parse criteria directly from public NCD/LCD text
- A second reviewer pass that critiques borderline findings before the human sees them
- Larger eval set with adversarial cases (contradictory notes). Stale test dates now have their own eval: [`evals/date_results.md`](evals/date_results.md) edits only the dates in a clean case, and the date rule catches all 8 stale, undated or ambiguous variants that the quote guard alone passed as ready to submit

## Reproduce the offline checks

No key, no installs, no cost. These are the checks CI runs:

```bash
python -m unittest discover -s tests -v
python evals/guard_eval.py
python evals/run_evals.py --check
python evals/date_eval.py --check
python -m priorauth review --case examples/cases/case_01.json --offline
```

## Limits

- Six synthetic cases and 30 criterion labels show failure modes; 28/30 is
  not an accuracy estimate for real charts.
- The model reviews were recorded in July 2026 and are replayed offline. The
  guard and the recommendation rules are recomputed on every run, so later
  rule changes (such as the 30-day test window) are covered by unit tests and
  the date eval, not by new model runs.
- The date rule checks configured measurement timestamps only. It does not
  infer clinical eligibility, and it does not yet tie a quoted test result to
  a specific structured measurement.
- Policies are simplified illustrations, not any plan's coverage criteria or
  a clinical decision.
- No live model calls are part of these checks. GitHub-hosted checks stopped
  running on this private repo on Dec 22, 2026 (an account billing block,
  not a test failure); changes since then were tested locally with the
  commands above.

## Status

This is a stopping point: the offline review, guard, rules and evals are
complete and reproduce the committed results. The Roadmap items are ideas,
not work in progress. This is a personal project.

## Responsible use

All patient data in this repository is **synthetic**. Policies are **illustrative** simplifications of publicly available Medicare coverage criteria and must not be used for real coverage or clinical decisions. This is a personal weekend project for learning and demonstration — see [DISCLAIMER.md](DISCLAIMER.md).

## Author

**Musharraf Shaikh** — healthcare data professional building at the intersection of AI and US healthcare. [LinkedIn](https://www.linkedin.com/in/musharraf-shaikh/)

Built over the July 4th 2026 long weekend in Claude Cowork, pair-building with Claude Fable 5 — from use-case discovery to code, evals, and docs.

*Personal project. Views and code are my own — not affiliated with, endorsed by, or based on any employer's data, processes, or systems.*

MIT License — see [LICENSE](LICENSE).
