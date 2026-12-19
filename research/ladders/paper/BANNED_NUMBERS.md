# BANNED_NUMBERS — contract-size ladders paper

Numbers that once appeared in drafts or evidence packs but are now WRONG or
SUPERSEDED. Any occurrence of these in a `.tex`, abstract, cover letter, slide,
or reviewer response is a hard failure: fix before anything else proceeds.

Numbers enter this list in the same commit that retires them; they never leave.

| Banned value(s) | Where it once lived | Why banned | Replaced by | Date banned |
|---|---|---|---|---|
| February 2 to April 30 | Table 1 note (first draft of make_tables.py) | the first session date in the sample is February 3, 2025 | "60 session dates from February 3 to April 30, 2025" | 2026-12-04 |
| 0.414 | working notes on the simulated mechanical gap at k = 4 | arithmetic slip (0.503 - 0.089 uses the fair-value IS, not the k = 1 midquote IS) | \SimGapKFour (0.40) from make_tables.py | 2026-12-04 |

## Enforcement
- `evidence-gate` greps every manuscript file against column 1 on every pass.
- A banned number match is a hard fail even inside a comment or an appendix.
- When banning a family (e.g., all outputs of a retired specification), list each
  typeset variant that ever appeared, not just the headline value.
