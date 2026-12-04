# 0005. Secret-seeded sampling for the random control group

- Status: accepted
- Date: 2026-12-04

## Context

The random control group is the only unbiased sample of declarations. It has to satisfy three
requirements that pull against each other: an auditor must be able to reproduce a past selection; a
trader must not be able to predict it or dodge it by cancelling and resubmitting; and no officer
should be able to influence it.

## Decision

The draw is `HMAC-SHA256(seed, declaration_id)` mapped to a number in `[0, 1)` and compared with the
segment's rate from the policy. The seed is a deployment secret of at least 32 bytes. A decision
records the seed's public identifier, the segment, the rate and the draw, never the seed.

The draw depends on the declaration id only, not on its version or content.

## Consequences

- Whoever holds the seed can recompute any past draw; nobody else can predict one.
- Amending a declaration does not change whether it was selected.
- Selection is independent of rules, signals and the officer handling the declaration.
- Rotating the seed means a new identifier; decisions made under an old seed can only be re-verified
  by someone who kept it. Seed custody is an operational responsibility.

## Alternatives considered

- **A pseudo-random generator with a stored state.** Not reproducible per declaration without
  replaying the whole sequence, and order-dependent under concurrency.
- **A public hash of the declaration id.** Reproducible, but predictable by anyone who can guess or
  choose an id.
