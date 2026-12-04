# Measuring the bullet guard

`tailor._sanitize_selected_bullets` reverts a rewritten bullet to its verified
wording when the rewrite says something the source does not. Unit tests pin
single behaviours. This measures the guard as a whole, on labeled rewrites.

```bash
cd apps/api
uv run python -m job_os.scripts.fabrication_guard_eval --misses
uv run python -m job_os.scripts.fabrication_guard_eval --cases tests/fixtures/fabrication_guard/heldout.json
```

No LLM, no network, no database. `tests/test_fabrication_guard_eval.py` runs
both sets in CI and fails if either number gets worse.

## Two numbers, because either one alone is easy to game

- **Catch rate:** the share of `fabricated` rewrites the guard reverts.
  Reverting everything scores 100%.
- **False-revert rate:** the share of `honest` rewrites it reverts anyway.
  Reverting nothing scores 0%. Each false revert throws away a true, better edit.

`unsupported_outcome` ("eliminating manual data entry") is marked `known_gap`.
It needs semantic judgment the guard does not attempt, so it is reported but
kept out of the headline catch rate.

## The two sets

| Set | Cases | Written how |
| --- | --- | --- |
| `cases.json` | 77 | By hand, aimed at the weak spots a probe found. A stress test, not a production rate. |
| `heldout.json` | 83 | Separately, from the category definitions only, without sight of the implementation. Never tuned against. |

## Results

| | Catch rate | False-revert rate |
| --- | --- | --- |
| `cases.json`, before | 37% (17/46) | 35% (11/31) |
| `cases.json`, after | 100% (46/46) | 0% (0/31) |
| `heldout.json`, before | 64% (28/44) | 36% (12/33) |
| `heldout.json`, after | 91% (40/44) | 9% (3/33) |

What changed is `services/claim_guard.py`, which compares claims after
normalizing them rather than comparing surface strings:

- **Technologies** come from the skill alias table plus a list of common named
  tools, canonicalized, so "Postgres" and "PostgreSQL" are one claim. A named
  technology outside the old 30-term list (Snowflake, Airflow, GraphQL...) now
  counts. A source technology licenses the ones it implies (PostgreSQL implies
  SQL). Names that are also English words (React, Spark, Go) count only when
  capitalized, and "go live" is never the Go language.
- **Quantities** are normalized: 1200, 1,200 and 1.2K are equal; 30% and
  30 percent are equal; "two" is 2. Quantities written in words ("tripled",
  "thousands", "a dozen") are now claims.
- **Role inflation**, the same shape as `upgrades_status` and
  `drops_team_credit`: "Led", "Architected", "Owned" or "company-wide" in a
  rewrite whose source does not say it.

Still missed on the held-out set, so the next things to look at:

- Tools outside the vocabulary (BrowserStack; Room and WorkManager on Android).
  A closed list will always have a tail.
- "rolled out ... to production" from a source that says "ran a pilot".
  `upgrades_status` does not know the phrase "rolled out".
- "every account page": "page" is not one of the reach nouns.

Still reverted on the held-out set: all three come from rules that were already there.

- `drops_team_credit` does not accept "Worked with a senior engineer" as
  keeping shared credit, so two honest rewrites of an "Alongside a senior
  engineer" source get reverted.
- `inflated_rewrite` reverts one honest rewrite that grew from 15 to 23 words.

`cover_letter.py` and `interview_prep.py` still use the old `NUMBER_RE` and
`_technology_terms` comparisons, so they have the same gaps. Moving them onto
`claim_guard` is a separate change.
