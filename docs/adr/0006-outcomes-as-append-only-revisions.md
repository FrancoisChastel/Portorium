# 0006. Inspections captured on the go, AI proposals with provenance, and signed append-only reports

- Status: accepted
- Date: 2026-12-08

## Context

To learn whether a rule or a signal targets well, the core must know what each inspection found.
That record is evidence: the measurement of every rule against the random control group rests on
it, so it must not be rewritten silently.

Officers inspect in yards and warehouses, are interrupted, and have little time. They correct what
they see on the declaration as they go. AI services and an assistant can propose findings and draft
text, but the core's rule is that AI advises and a person decides (design rule 6). Administrations
describe findings in their own words, aligned on WCO categories, and that vocabulary changes over
time.

The concept documents left open what values an inspection result can take (feature review, §D).

## Decision

**An inspection is a draft until it is signed.**

- It is opened on a **decision**, that is, on one declaration version. The decision is what
  ordered the control. There is one open inspection per decision.
- The draft is saved on the server after every change, and edits carry a version for optimistic
  concurrency.
- It holds the officer's **corrections** to the declaration (declared value and value found), the
  **findings**, a **check of each reason** for the inspection (confirmed, not confirmed, not
  checked), the inspection performed, a comment and an optional **intelligence signal**.

**Every finding records where it came from.**

- `source` is one of `correction`, `officer`, `assistant` or `plugin:<id>`.
- `status` is `proposed`, `accepted` or `dismissed`.
- **A correction proposes the proper finding** through the taxonomy's correction mappings (data,
  not code). The best match is pre-selected and the officer confirms it, picks another, or records
  an **administrative correction with no finding, which needs a written justification**.
- **Automatic findings** proposed by plugins in their signal answer, an optional field, are
  confirmed by the officer, which creates a typed finding, or **rejected with a reason**.
- **AI assist** turns one sentence into candidate findings through a text-to-finding plugin. It is
  not a chat: a candidate opens the finding form pre-filled, and nothing is saved until the officer
  saves. Delegated tokens stay read-only.

**The inspection also records** which of the declaration's documents were checked, how the
inspection was performed as configured per control type, and the scan result: entered by hand,
or proposed by a scanner connector when one is switched on.

**Signing produces an immutable report.**

- Automatic findings must be confirmed or rejected first. Conflicts and required fields are checked
  by the server, not only in the console.
- The result is **derived from the accepted findings**: `irregularity` if any finding's type is
  marked as an infraction, otherwise `compliant`. `inconclusive` and `not_performed` are entered
  explicitly, with a reason. Only `compliant` and `irregularity` count in statistics.
- The **structured report** is built by a pure, deterministic function from the decision, the
  inspection and the taxonomy's wording. It is stored as an outcome revision, and an audit entry
  carries its hash, in the same transaction.
- On PostgreSQL a trigger refuses updates and deletes on revisions.
- A correction after signing reopens a draft from the last revision and produces a new revision.
  Both are kept.

**The taxonomy is versioned data.** It is written by one person and approved by another, like the
policy. Each report names the taxonomy version it used. The core ships no taxonomy; an example
aligned on WCO categories lives under `examples/`.

In 0.2 one officer signs. The report names the officer, and for each finding who proposed it and
who accepted it.

## Consequences

- Most findings come from what the officer already did. The final step is a review, not data entry.
- The report cannot contradict its findings, and it reads the same after the taxonomy changes.
- AI's contribution is visible in every report. Acceptance and dismissal rates per plugin can be
  measured later.
- Reason checks let analysts see whether each rule's hypothesis held, not only whether something was
  found.
- Plugin proposals live in the plugin-call record, outside the decision result, so replaying a
  decision is unaffected.
- Drafts are mutable working state. Only their opening, signing and abandoning are audited; the
  signed report is the record.
- Reports identify officers. 0.2 offers no aggregation by officer; any later one must first answer
  the legal question of monitoring staff performance (gap G15).
- Four-eyes sign-off, photo evidence and sending corrections back to the declaration system are not
  in 0.2.

## Alternatives considered

- **A form filled in at the end.** Simple to build, but slow, and officers forget or skip details.
  It was the prototype's model.
- **A conversational assistant for findings.** Considered and dropped: one sentence to a proposed,
  pre-filled finding is faster and keeps the officer in the form they know.
- **Letting plugins or the assistant write findings directly.** Fast, but it would let AI decide
  what an inspection found, against design rule 6.
- **Editable reports with an audit trail.** The audit log would show the change, but statistics
  computed earlier would silently stop matching the rows.
- **One outcome per declaration, across versions.** An amendment can change what was inspected, so
  the outcome would no longer match the decision that ordered the control.
- **A result entered by the officer, independent of the findings.** It invites contradictions
  between the result and the findings.
- **Correction-to-finding rules in code.** Faster to write, but it would put one administration's
  practice in the core, against design rule 7.
