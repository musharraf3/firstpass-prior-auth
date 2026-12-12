# Quote guard: old fuzzy match vs. strict check (FirstPass)

Real quotes from the recorded model outputs in examples/outputs: 36.

| Quotes | Old guard accepts | Strict check accepts |
|---|---|---|
| Real, as the model wrote them | 35 | 35 |
| Tampered: changed number (18) | 18 | 0 |
| Tampered: dropped negation (5) | 5 | 0 |
| Tampered: added negation (2) | 2 | 0 |
| Tampered: swapped word (9) | 9 | 0 |

Each tampered quote is a real quote with one edit that changes its meaning.
A tampered quote the guard accepts would be shown to a reader as verified.

Reasons the strict check gave: changes_number 18, changes_wording 9, changes_negation 6, cuts_off_negation 1
