# 0006. Inspection outcomes as append-only revisions, with findings from a versioned taxonomy

- Status: accepted
- Date: 2026-12-08

## Context

To learn whether a rule or a signal targets well, the core must know what each inspection found.
An outcome is evidence: the measurement of every rule against the random control group rests on
it, so it must not be rewritten silently. Officers do make mistakes, though, and need to correct
what they recorded. Administrations also describe findings in their own words, and the vocabulary
changes over time, so a finding recorded last year must still read correctly after a change.

The concept documents left open what values an inspection result can take (feature review, §D).

## Decision

- An outcome belongs to a **decision**, that is, to one declaration version. The decision is what
  ordered the control.
- An outcome is never updated in place. A correction is a **new revision** that supersedes the
  previous one. On PostgreSQL a trigger refuses updates and deletes, as it does for decisions.
- Each revision names the **taxonomy version** it was recorded against. The taxonomy is a
  versioned document, written by one person and approved by another, like the policy. The core
  ships no taxonomy; an example aligned on WCO categories lives under `examples/`.
- The result is **derived from the findings**: `irregularity` if any finding's type is marked as an
  infraction, otherwise `compliant`. `inconclusive` and `not_performed` are entered explicitly with
  a reason. Only `compliant` and `irregularity` count in statistics.
- In 0.2 one verifier records and signs an outcome. Every revision is written to the audit log with
  a hash of its content, and verifying a decision also checks its outcomes against those hashes.

## Consequences

- An outcome's history is complete: who recorded what, when, and what replaced it.
- Changing the taxonomy never changes how an old outcome reads.
- The result cannot contradict the findings, because it is computed from them.
- Outcomes identify officers. 0.2 offers no aggregation by officer; any later one must first answer
  the legal question of monitoring staff performance (gap G15).
- Four-eyes sign-off is not enforced yet; it arrives with verifier allocation.

## Alternatives considered

- **One outcome per declaration, across versions.** An amendment can change what was inspected, so
  the outcome would no longer match the decision that ordered the control.
- **Editable outcomes with an audit trail.** The audit log would show the change, but statistics
  computed earlier would silently stop matching the rows.
- **A result entered by the officer, independent of the findings.** It invites contradictions
  between the result and the findings, and it was the source of inconsistencies in the prototype.
- **The taxonomy as code.** It would put one administration's vocabulary in the core, against
  design rule 7.
