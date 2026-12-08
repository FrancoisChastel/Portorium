# 0006. Inspections with recorded provenance, and signed reports that can be re-verified

- Status: accepted
- Date: 2026-12-08 (revised before release, after an independent review)

## Context

To learn whether a rule or a signal targets well, the core must know what each inspection found.
That record is evidence, because every rule is measured against the random control group with it.
It must be complete, it must say who proposed what and who decided, and, like a decision, it must
be checkable years later.

Officers correct the declaration as they inspect. AI services and a text-to-finding plugin propose
findings, but AI advises and a person decides (design rule 6). Administrations describe findings
in their own words, in several languages, and that vocabulary changes over time.

## Decision

**An inspection is a draft owned by one officer until it is signed.**
- It is opened on a decision, that is, on one declaration version. Another officer can take it
  over, with a reason, and that is audited.
- Each change is an event in an append-only, hash-chained log belonging to that inspection. The
  global audit log records only opening, take-over, signing and abandoning.
- States are `open`, `pending_external` (awaiting a laboratory, an origin verification or a
  valuation query) and `signed`.

**Every finding records where it came from:** a correction, an automatic finding from a plugin, the
text-to-finding plugin, or the officer.
- A correction proposes the proper finding through the findings list's mappings. The officer
  confirms it, picks another, or records an administrative correction with a written
  justification.
- An automatic finding is confirmed, which creates a typed finding, or rejected with a reason.
- A text-to-finding call is made by the core, and its request, versions, candidates and the
  officer's choice are recorded.
- Nothing proposed by AI enters a report without the officer's acceptance.

**Reason checks are the officer's own.** For each reason, the officer answers confirmed, not
confirmed or not checked, without a pre-filled answer, so the answers are independent evidence
about the rule.

**Signing freezes the inputs and signs the report.**
- The outcome row stores everything the report was built from:
  - the corrections, findings with their provenance and decisions, reason checks and checklist
    ticks;
  - the inspection details, documents checked, observations and intelligence signal;
  - the timestamps;
  - the versions of the findings list, the settings, the policy, and the report builder.
- `build_report(frozen_inputs)` is a pure function that produces code-based JSON. Its hash is
  signed with the platform key and recorded in the audit log.
- The report is rendered in the administration's official language; other languages are courtesy
  translations of the same JSON.
- `POST /v1/reports/{id}/verify` rebuilds the report from the frozen inputs and checks the hash,
  the signature and the audit binding.

**Signed reports are append-only.** A correction produces a new revision from the last one. Both
are kept, and a PostgreSQL trigger refuses updates and deletes.

**The result is derived from the accepted findings:**
- `irregularity` if any finding's type is an infraction, otherwise `compliant`;
- `inconclusive` and `not_performed` are explicit, with a reason;
- severity is kept, so material findings can be counted on their own.

**The findings list is versioned data,** written by one person and approved by another. Each
report names the version it used.

## Consequences

- A report can be checked years later the way a decision can: same inputs, same report, valid
  signature.
- The contribution of AI is visible in every report, and acceptance and rejection rates per plugin
  can be measured.
- Reports identify officers. 0.2 computes nothing per officer (gap G15; the performance view is
  0.3).
- Four-eyes sign-off, photo evidence and sending corrections back to the declaration system are
  not in 0.2.

## Alternatives considered

- **Mutable draft tables, reused when a report is corrected.** Simpler, but only the hash could be
  checked; the report could not be rebuilt.
- **A conversational assistant for findings.** Dropped: one sentence turned into a proposed,
  pre-filled finding is faster, and keeps the officer in a form they know.
- **Letting plugins or the assistant write findings directly.** It would let AI decide what an
  inspection found.
- **Pre-answering reason checks from the findings.** Faster, but it would turn rule feedback into
  an echo of the findings.
- **Reports in the officer's interface language.** A legal record needs one official language.
