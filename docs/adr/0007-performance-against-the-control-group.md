# 0007. Rule and signal performance measured against the random control group

- Status: accepted
- Date: 2026-12-08

## Context

Outside the random control group, a declaration is inspected because something flagged it. Hit
rates computed on those inspections say how precise a rule is, but not how much it misses or
whether it does better than chance. Only the control group, selected for no reason at all, gives an
unbiased base rate, recall and lift.

The control group is stratified: each segment of the policy can have its own sampling rate. Pooling
the selected declarations without correction over-represents the segments sampled at higher rates.
Customs volumes are also uneven, so some rules will have few inspected declarations, and a single
number would then mislead.

## Decision

- **Precision** (hit rate) is computed on every declaration the rule fired on and that has an
  outcome. **Base rate, recall and lift** are computed on the control group only.
- By default, overall estimates over several segments are **weighted by the inverse of each
  segment's sampling rate** (Horvitz–Thompson), with their stratified variance. Per-segment figures
  are shown as well.
- Every proportion carries a **Wilson interval**. Lift carries a delta-method interval on its log.
- Below a **minimum number of inspected declarations**, the answer is "insufficient data", never a
  number.
- The weighting, the confidence level and the minimum are **configurable**: settings give the
  deployment's defaults and bounds, a request may override them within those bounds, and every
  response states the method it used.
- Statistics are computed as pure functions, separate from the queries that feed them.

## Consequences

- An analyst can tell a rule that beats random from one that only looks good on the declarations it
  chose itself.
- Numbers without an interval do not exist anywhere in the API or the console.
- The figures depend on outcomes being recorded. The share of controls that have an outcome is
  reported next to each measure, so low capture is visible.
- A documentary check finds less than a physical one, so results can be broken down by the control
  type actually performed.
- Nothing here combines rules or signals into a score (design rule 1).

## Alternatives considered

- **Unweighted pooling.** Simpler, but biased as soon as segment rates differ. Kept as an option for
  administrations with a single rate, where both are equal.
- **Bootstrap intervals.** No closed form needed, but they are random unless seeded, slower, and
  harder to reproduce in an audit.
- **Precision only.** Easy, and what the prototype showed, but it cannot reveal what a rule misses.
