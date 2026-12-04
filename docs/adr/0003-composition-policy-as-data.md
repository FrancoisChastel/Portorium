# 0003. Composition policy as data

- Status: accepted
- Date: 2026-12-04

## Context

A channel decision draws on several independent layers: expert rules, statistical scores and a
random control group. A common approach blends them into one score. That lets a weak statistical
score dilute a confident rule hit, and makes the decision hard to explain.

Administrations also use different channels (three colours, four colours) and control types, and
change their thresholds over time. A past decision must stay explainable after such a change.

## Decision

Layers are composed in strictness order, never averaged. From the strictest channel down, the first
channel that anything calls for wins; within a channel a rule hit takes precedence over a signal
threshold. The random control group is applied last and can only raise an outcome.

The vocabulary, thresholds and sampling rates live in a policy document that is stored, versioned and
approved by a second person. The algorithm is fixed in code; the policy only supplies its parameters.

## Consequences

- Every decision names the layer and the rules or signals that determined it.
- Changing a threshold is a reviewed, audited change, and old decisions keep pointing at the policy
  version they were made under.
- The core contains no country's channel names.
- A cost-benefit or capacity-aware policy would be a new algorithm, introduced by a later record,
  not a setting.

## Alternatives considered

- **Weighted risk score.** Rejected for the reasons above.
- **A fully scriptable policy (ordered steps or an expression).** More flexible, but it would let a
  policy silently ignore rule hits, and it is harder to review.
