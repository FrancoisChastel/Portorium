# 0007. Rule and signal performance against the random control group

- Status: accepted
- Date: 2026-12-08 (methods revised before release, after an independent review; decisions
  taken while implementing added on 2026-12-09)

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

**The control group counts each declaration once.** The draw is per declaration:
- a declaration is a member as of `as_of` if any version decided by then was selected;
- it is counted once, at its **first selected version**, which gives its segment, rate and
  weight, so an amendment into a segment with a lower rate leaves it in at that weight;
- its outcome is its latest report signed by `as_of`;
- it is **non-response**, not clean, when it was never inspected, when that report is
  `not_performed` or `inconclusive`, or when the report inspected a version earlier than the first
  selected one.

**The random reference.** Random checks are a random sample only at the control type the policy
gives them; elsewhere they are the ones something sent to a stricter control. Base rates, lifts
and recalls are computed only within the random control type, from the members checked at it; at
any other control type they are `no_random_reference`, and only the census precision is shown.

**What a rule flags.** A rule version flags a declaration if it hit any version decided by
`as_of`. Its census keeps the declarations whose latest report is performed and of the version
first flagged or a later one. It is measured only on the random checks it could have flagged: those
with a version, up to the one inspected, decided where it was evaluated; and a random check counts
as flagged only if a version up to the one inspected was flagged.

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
- A figure is shown only with enough inspections in each cell (by default 30), and enough
  **events** in each cell of random checks (by default 10 irregularities). Below that, the answer
  is "not enough inspections yet". A census needs no event, so a rule that finds nothing is shown.
- The minimum is a deployment setting with no per-request override, so nobody can shop for a
  method that makes a rule look good.

**Material irregularities.** Lift is also reported counting only infractions of medium or high
severity (`material_irregularity`).

**Configuration.** The weighting and the confidence level are settings with bounds. Every response
states its method and its `as_of`. The method is chosen by the rule, not by the request: hybrid,
or control-group for a rule that recommends the default channel.

**Statistics are computed by pure functions,** separate from the queries that feed them.

## Decided since

Settled while implementing (phase P4), and applied above:

- **No daily counts are kept.** Every figure is computed from the decision index and the report
  rows as of `as_of`. On 500,000 synthetic decisions in PostgreSQL, with no new index, a page of 50
  rule versions (the default) answers in under 4 seconds, a page of 100 in under 7, and every
  other route in under 3
  ([statistics.md](../statistics.md#how-fast-it-is)); daily aggregates would add a table, a job and
  a second truth for little gain.
- **The control-group unit** is the first selected version, with the non-response cases above.
- **The control-group lift's interval.** Flagged random checks are part of all random checks, so
  the interval is Miettinen and Nurminen's for flagged against unflagged random checks, mapped to
  the lift through `RR / (s RR + 1 - s)`, taking the extremes over Wilson's interval for the share
  flagged `s` as well. It is conservative: seeded replications held the true lift 97% to 99.6% of
  the time at 95%, where treating `s` as known held it as little as 56% of the time.
- **Recall** is measured within the control type performed, like everything else.
- **Material** means an infraction of medium or high severity; statistics call it
  `material_irregularity`, apart from the signed report's "material findings" (any finding of
  medium or high severity).
- **Selectivity** counts decided versions: those flagged over those the rule was evaluated on.
- **The census overlaps the control group** (the random checks a rule flagged are in both). That
  makes the hybrid interval conservative; the overlap is kept so that the census is complete.
- **A threshold** is `(signal, at_least, channel, control_type)` and flags only under a policy
  that holds it.
- **The minimum** has bounds: at least 5 irregularities and 20 inspections per cell, with no more
  irregularities than inspections.

After an independent review of the implementation:

- **No random reference outside the random control type.** A physical rule measured against the
  random checks rules had sent to a physical check showed a lift of 1.03 where the truth was about
  6, and a recall of 1. Design rule 3 forbids filtering the control group, and that cell is a
  filtered group. Base rate, lift and recall are withheld there with their own status,
  `no_random_reference`, distinct from `not_enough_inspections`, since more of the same random
  checks would not help.
  Within the random control type, the lift is one among the declarations that nothing sent to a
  stricter control.
- **Only the random checks a rule could have flagged.** A version live for the last tenth of the
  period showed a recall of 0.04 against 0.40, because the random checks decided before it existed
  counted as missed. Base rate, recall and the control-group figures now use only the members with
  a version, up to the one inspected, decided under a rule set (or policy) that holds it.
- **`inconclusive` is non-response,** as `not_performed` is, and each cell gives its inconclusive
  share.
- **A census needs inspections, not irregularities,** so the worst rules are shown; the score
  interval was chosen for exactly that.
- **The random-check monitor** compares within each control type and answers per calendar month
  that has ended.

After a second review:

- **A late version's weights come from its own period.** The response adjustment of the weights
  had been counted over every random check: with a backlog of 70% in one segment during a
  version's period, its base rate read 0.081 against 0.120. It is now counted over the random
  checks the version could have flagged, and so are the segments named unrepresented.
- **A recall that could only be 0 is withheld.** A rule recommending a control stricter than the
  random control type never has its flagged random checks at that control type.
- **The monitor's cells.** Five officers per office did not stop one officer's physical checks from
  being their office's physical figure. Every figure's cell (office or network, control type,
  kind) needs five officers, and cells are withheld together until the withheld ones reach five.
- **The monitor's random checks** are those whose controlling decision was drawn with a baseline
  that was not a control, rather than those with no reason in the basis: a hit on the default
  outcome is in the basis without sending anything to a control. They are the unflagged part of
  the set the base rates rest on; a drawn declaration whose baseline was already a control counts
  as targeted, since its officer was given reasons.

After the final review:

- **The officer minimum applies per measure.** A waiting time or a checklist is not on every
  report, so a cell of six officers could count one officer's checklists. Each figure needs five
  officers among the reports it counts, with the same folding within each measure.
- **Random control types** are those of the policies the members were drawn under, so a type no
  random check was drawn at has no random reference.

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
