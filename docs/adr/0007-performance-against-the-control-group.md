# 0007. Rule and signal performance against the random control group

- Status: accepted
- Date: 2026-12-08 (methods revised before release, after an independent review)

## Context

Only the random control group, selected for no reason at all, gives an unbiased base rate, and only
it can show what a rule misses. Three facts shape how to use it:
- **It is small.** A few percent of declarations.
- **It is stratified.** Each segment has its own sampling rate.
- **It is inspected differently.** A random check is done at the policy's random control type,
  often lighter than what a rule asks for.

Not every control yields a usable result either. Results may be missing, inconclusive or not
performed.

## Decision

**Lift, by default, is "hybrid".**
- The numerator is the rule's precision over every declaration it flagged that went to a control
  channel. Each of these is inspected, so this is a census, not a sample.
- The denominator is the control group's irregularity rate.
- Both are computed within the control type actually performed.
- The control-group-only lift, using only random checks the rule also flagged, is used for
  **recall**, and for rules that recommend the default channel.

**The control group counts each declaration once.** The draw is per declaration, so an amended
declaration counts once, at the version inspected (or the latest).

**Weights.**
- Overall figures across segments are weighted by the inverse of the sampling rate and the inverse
  of the response rate in each segment.
- The response rate (the share of controls with a usable result) is shown next to every figure.
- Per-segment figures are shown as well.

**Intervals.**
- For lift, a score interval for the ratio of proportions (Koopman, or Miettinen–Nurminen),
  defined even with zero events.
- Wilson for unweighted proportions; for weighted ones, Wilson on the effective sample size.

**Minimum.**
- A figure is shown only with enough **events** in each cell (by default 10 irregularities and 30
  inspections). Below that, the answer is "not enough inspections yet".
- The minimum is a deployment setting with no per-request override, so nobody can shop for a
  method that makes a rule look good.

**Material findings.** Lift is also reported for findings of medium or high severity.

**Configuration.** The weighting and the confidence level are settings with bounds. Every response
states its method and its `as_of`.

**Statistics are computed by pure functions,** separate from the queries that feed them.

## Consequences

- Most rules get a usable lift within weeks rather than years: about 150 random inspections are
  enough to detect a lift of 2, against several thousand with the control-group-only estimator.
- Comparing within the control type performed removes the inflation that comes from inspecting
  flagged declarations more thoroughly.
- Missing results are not treated as clean.
- No figure is shown without its interval, n and response rate. Nothing combines rules or signals
  into a score (design rule 1).

## Alternatives considered

- **Control-group-only lift everywhere.** Unbiased in principle, but starved: a rule that flags 1 in
  80 declarations meets only a handful of random checks.
- **A delta-method interval on the log ratio.** Simple, but undefined at zero events, so a rule that
  never hits could never be flagged.
- **Unweighted pooling.** Biased as soon as segment rates differ. It stays available for
  administrations with a single rate.
- **A minimum counted in inspections.** At a base rate of 3%, 30 inspections often contain no event
  at all.
