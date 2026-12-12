# Quote guard: old fuzzy match vs. strict check (ClearAnswer)

Real quotes from the recorded model outputs in examples/outputs: 36.

| Quotes | Old guard accepts | Strict check accepts |
|---|---|---|
| Real, as the model wrote them | 35 | 35 |
| Tampered: changed number (18) | 18 | 0 |
| Tampered: dropped negation (5) | 5 | 0 |
| Tampered: added negation (2) | 2 | 0 |
| Tampered: swapped word (9) | 9 | 0 |
| Tampered: flipped sign (18) | 18 | 0 |
| Tampered: added comparison (18) | 18 | 0 |
| Tampered: un-/in- antonym (2) | 2 | 0 |
| Tampered: cut off a negation (7) | 7 | 0 |
| Tampered: added math symbol (18) | 18 | 0 |
| Tampered: negation further back (8) | 8 | 0 |
| Tampered: joined two sentences (35) | 35 | 0 |
| Tampered: dropped range or fraction separator (35) | 35 | 0 |

Each tampered quote is a real quote with one edit that changes its meaning,
or a passage lifted from the source in a way that changes it: from after a
negation, across a sentence break with the break dropped, or around a
range, fraction or date with its separator dropped.
A tampered quote the guard accepts would be shown to a reader as verified.

Reasons the strict check gave: changes_number 71, changes_operator 36, crosses_sentence 35, cuts_off_negation 16, changes_wording 11, changes_negation 6
