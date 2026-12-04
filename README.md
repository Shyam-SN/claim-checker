# Policy answer checker

A support assistant answers customers from a policy document and sometimes adds
things the policy never says. This CLI splits an answer into claims and gives each
claim a verdict against the policy (**SUPPORTED**, **PARTIAL**, **UNSUPPORTED** or
**CONTRADICTED**), along with the policy sentence it matched and the reason.

Requires Python 3.10+. Standard library only: no installs, no APIs, no downloads.
Run every command from the repository root.

## Quick start

Run the tests (one command):

```sh
python3 -m unittest
```

Try it:

```sh
python3 -m checker check --reference examples/refund_policy.txt \
  --answer-text "You can get a full refund within 30 days. Shipping is free."
```

```text
[0] SUPPORTED: You can get a full refund within 30 days.
  anchor s0 (coverage 1.000): Customers can request a full refund within 30 days of purchase.
  why: coverage >= 0.8; guards pass; no unmatched risk tokens; conditions retained
  unmatched tokens: (none)

[1] UNSUPPORTED: Shipping is free.
  closest comparison s3 (coverage 0.500): Shipping fees are non-refundable.
  why: unmatched risk token: free
  unmatched tokens: free
```

More examples:

```sh
# Contradiction: the policy says 30 days
python3 -m checker check --reference examples/refund_policy.txt \
  --answer-text "You have 60 days to request a refund."

# Machine-readable output
python3 -m checker check --reference examples/refund_policy.txt \
  --answer-text "Digital products are refundable once downloaded." --format json
```

### CLI

| Option | Meaning |
| --- | --- |
| `--reference FILE` | Policy text (UTF-8). Required. |
| `--answer FILE` / `--answer-text STR` | The answer to check. Give exactly one. |
| `--format text\|json` | Output format. Default `text`. |

| Exit code | Meaning |
| --- | --- |
| `0` | Every claim is SUPPORTED |
| `1` | At least one claim is PARTIAL, UNSUPPORTED or CONTRADICTED |
| `2` | Bad input: invalid arguments, unreadable or non-UTF-8 file, empty text |

Exit code 1 means the checker can gate a prompt or model change in CI.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| SUPPORTED | The claim's content words appear in one policy sentence, numbers and negation agree, and nothing risky is added or dropped. |
| PARTIAL | Substantial overlap, but something is missing: a dropped condition ("within", "only"), or an extra risk word on an otherwise well-matched claim. |
| UNSUPPORTED | The policy doesn't back it: low overlap, or an invented promise ("free", "bonus", a new timeframe). |
| CONTRADICTED | It matches a policy sentence but conflicts with it: a different number in the same unit, or a flipped negation. |

## How it works

1. **Split into claims.** Answer and reference are split at sentence punctuation,
   semicolons and line breaks; decimal points are kept intact. Indices are zero-based.
2. **Normalize.** Lowercase, expand negative contractions, drop the `STOPWORDS`
   list in `core.py` (articles, pronouns, filler verbs), and strip one suffix
   (`ing`, `ed`, `es`, `s`) when at least four letters remain. Risk and condition
   words are always kept.
3. **Coverage.** Shared non-numeric content tokens ÷ the claim's content tokens.
   Numbers are left out here and checked separately.
4. **Anchor first, guards second.** The highest-coverage policy sentence becomes the
   anchor. On a tie, prefer the sentence whose numbers and negation agree, then
   document order. Number and negation checks run **against the anchor only**, so
   "30 days" can't be contradicted by an unrelated "5-7 business days" sentence.
5. **Quantity guard.** A quantity is a number or range plus its unit: `(30, day)`,
   `(5-7, business day)`, `(50, $)`, `(10, %)`. Same unit with a different value →
   contradiction. A unit the anchor doesn't have → unmatched quantity (treated as
   risk, never as a contradiction).
6. **Scoped negation guard.** A negation (`not`, `no`, `never`, `without`,
   `cannot`, `non-`) applies to the next content word. It counts as a mismatch only
   if that word appears in both the claim and the anchor and only one side negates it.
7. **Risk words.** `only free all always guaranteed any unlimited extra bonus`, all
   negations, and unmatched quantities. Assistants usually invent a promise by adding
   one of these words.
8. **Condition words.** `only unless except if within before after`. If the anchor
   has one and the claim drops it, an otherwise SUPPORTED claim becomes PARTIAL.

**Decision order for each claim:**

1. Coverage ≥ 0.5 and a guard mismatch → **CONTRADICTED**
2. Coverage ≥ 0.8, guards pass, no unmatched risk, no dropped condition → **SUPPORTED**
3. Unmatched risk word or quantity: below 0.8 → **UNSUPPORTED**, at 0.8 or above → **PARTIAL**
4. Coverage ≥ 0.5 → **PARTIAL**
5. Otherwise → **UNSUPPORTED** (at zero coverage: "no overlapping reference sentence")

The 0.8 and 0.5 thresholds are fixed, explainable heuristics, not calibrated
probabilities. Every verdict prints the anchor sentence and only the rules that
decided it.

## Cases and tests

`expected` = what a careful human reviewer would say. It is never adjusted to match
the checker's output. Where the checker disagrees with the human, the case is marked
`known_failure: true` with a note: the test skips it, and this README lists it.

All cases share `examples/refund_policy.txt`:

> Customers can request a full refund within 30 days of purchase. Refunds are issued
> to the original payment method within 5-7 business days. Digital products are not
> refundable once downloaded. Shipping fees are non-refundable. To start a refund,
> contact support with your order number.

Case schema: `{name, reference_file, answer, expected, note?, known_failure?}`.
Each expected record is `{claim, verdict, ref_index, why}`.

`tests/test_checker.py` runs every case as a named subtest, along with unit tests
for the guards, anchor ties, empty input and the CLI's JSON output and exit codes.

Results, generated from real CLI runs:

| Case | Human expectation | Checker | Anchor | Coverage | Result |
| --- | --- | --- | --- | --- | --- |
| `supported.json` #1 | SUPPORTED | SUPPORTED | s0 | 1.000 | pass |
| `unsupported.json` #1 | UNSUPPORTED | UNSUPPORTED | s4 | 0.167 | pass |
| `mixed.json` #1 | SUPPORTED | SUPPORTED | s4 | 1.000 | pass |
| `mixed.json` #2 | PARTIAL | PARTIAL | s0 | 1.000 | pass |
| `mixed.json` #3 | PARTIAL | PARTIAL | s4 | 0.857 | pass |
| `near_number_collision.json` #1 | SUPPORTED | SUPPORTED | s0 | 1.000 | pass |
| `near_number_collision.json` #2 | SUPPORTED | SUPPORTED | s1 | 1.000 | pass |
| `contradicts.json` #1 | CONTRADICTED | CONTRADICTED | s0 | 1.000 | pass |
| `contradicts.json` #2 | CONTRADICTED | CONTRADICTED | s2 | 1.000 | pass |
| `invented_promise.json` #1 | UNSUPPORTED | UNSUPPORTED | s3 | 0.500 | pass |
| `off_topic.json` #1 | UNSUPPORTED | UNSUPPORTED | none | 0.000 | pass |
| `known_failure_paraphrase.json` #1 | SUPPORTED | PARTIAL | s1 | 0.750 | known failure (skipped) |

The three required cases are `supported`, `unsupported` and `mixed` (the in-between
case). The rest are regression cases for bugs found while building it.

## Where it gets it wrong

- **Paraphrase** (the known-failure case). "Refunds arrive in 5-7 business days" is
  correct, but "arrive" ≠ "issued", so coverage is 0.75 → PARTIAL. Word overlap can't
  see synonyms.
- **Reversed roles.** "Merchants pay customers" and "Customers pay merchants" have
  the same tokens, so the first can be falsely SUPPORTED.
- **Negation scope is a next-word heuristic.** "Refunds are not always instant"
  negates "always", so "Refunds are instant" can be falsely SUPPORTED.
- **Ranges must match exactly.** "Within 7 business days" is CONTRADICTED by
  "within 5-7 business days", even though a human might accept the upper bound.
- **No unit conversion.** "7 hours" vs "5-7 business days" comes out UNSUPPORTED,
  not CONTRADICTED.
- **Facts spread across sentences** score low against each sentence on its own.
- Crude stemming, no spelled-out numbers ("thirty days"), and abbreviations can
  split claims badly.
- **Off-topic** answers come out UNSUPPORTED with no anchor; there is no separate
  OFF_TOPIC label.

This is a lexical review aid, not a proof of entailment.

## How I built it

Built with Codex. I had it propose a plan first, then reviewed each step before any
code was written.

- **Threshold.** Codex proposed SUPPORTED at 1.0 coverage. I checked that against our
  own policy: a correct answer ("You can get a full refund within 30 days") scored
  0.71. I changed it to 0.8 plus a risk-word rule, because invented promises are
  usually one extra word.
- **Number collision.** Codex flagged that "30 days" could trip the guard on the
  "5-7 business days" sentence. I chose anchor-first guards and unit matching over
  trying to infer "same event", and locked it in with `near_number_collision.json`.
- **My own mistake.** I labelled one paraphrase SUPPORTED without running my own rules
  on it. I fixed the case data, not the threshold, and kept the paraphrase as a
  visible known failure.
- **Found by hand.** "Shipping is free." came out CONTRADICTED for an accidental
  reason: the "non" in "non-refundable". The verdict looked plausible; only the
  explanation exposed the bug. I scoped the negation check and added
  `invented_promise.json`.
- **Relabelled a test.** A unit test expected PARTIAL for an invented "7 hours". It
  matched the code's behaviour, not human judgment, so I changed it to UNSUPPORTED
  with a comment explaining why.

## What I'd change

Replace word overlap with a small local entailment (NLI) model, and keep these
hand-labelled cases as the regression set. Compare precision and recall on
unsupported and contradicted claims before and after the switch, so it's a measured
decision rather than a guess. The paraphrase case should be the first to start
passing.

Also not done, to stay within the hour: flagging required facts the answer left out
(for example, "contact support with your order number").

## Layout

```
checker/core.py        rules: splitting, coverage, anchor, guards, verdicts
checker/cli.py         arguments, text/JSON output, exit codes
checker/__main__.py    python3 -m checker entry point
examples/              shared policy + hand-labelled JSON cases
tests/test_checker.py  case subtests, guard tests, CLI tests
```