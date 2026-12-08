# Inspections

An inspection records what an officer found when a declaration was controlled. This document
describes the **draft**: how an inspection is opened, owned, timed and written, where its findings
come from, and what the server checks. Signing the draft into a report, the report's signature and
its verification come next in 0.2; the decision to record outcomes this way is
[ADR 0006](adr/0006-outcomes-as-append-only-revisions.md).

The implementation is in [`src/portorium/inspections/`](../src/portorium/inspections/). The kernel
is pure: `events.py` (the typed events), `reducer.py` and `drafting.py` (the fold), `commands.py`,
`corrections.py`, `resolutions.py`, `findings.py`, `details.py` and `opening.py` (what the server
makes of a request), `checks.py` (problems and blockers), `clock.py` (active time), `chain.py` (the
hash chain) and `values.py`. `service.py`, `starting.py`, `lists.py`, `api.py`, `views.py` and
`orm.py` hold the database and the API.

## Contents

- [The lifecycle](#the-lifecycle)
- [Events](#events)
- [Ownership and offices](#ownership-and-offices)
- [Time](#time)
- [Corrections](#corrections)
- [Automatic findings](#automatic-findings)
- [Findings](#findings)
- [Reason checks, checklist and details](#reason-checks-checklist-and-details)
- [Problems and blockers](#problems-and-blockers)
- [Waiting list and "start next"](#waiting-list-and-start-next)
- [API](#api)
- [Storage and integrity](#storage-and-integrity)

## The lifecycle

```mermaid
stateDiagram-v2
    [*] --> open: opened (audited)
    open --> paused: pause
    paused --> open: resume
    open --> pending_external: pending
    pending_external --> open: resume
    open --> signed: sign (with the report)
```

An inspection is opened on a decision, so on one version of a declaration. A decision has **at most
one inspection being drafted** (not signed) at a time; the database enforces it with a partial
unique index. Opening records what was in force: the active finding taxonomy, the active settings
and the active policy. Opening needs an active taxonomy (`409 no_active_taxonomy`) and active
settings (`409 no_active_settings`), since findings are typed by the one and the checklist comes
from the other.

- `open`: the officer writes the draft.
- `paused`: the officer stopped; nothing can be written until they resume.
- `pending_external`: the inspection waits for something outside it, with a reason
  (`laboratory_analysis`, `origin_verification`, `valuation_query` or `other`, which needs a
  note) and an expected date. Resuming returns it to `open`.
- `signed`: set when the draft is signed into a report. A signed inspection never changes.

Taking over keeps the status: an officer can take over a paused or pending inspection.

## Events

The draft is the **fold of its events**: a pure reducer, `apply(state, event) -> state`, turns the
events into the draft, in order. Every change is an event; nothing about the draft is stored
anywhere else. Reading an inspection verifies its chain, folds its events again and checks that the
inspection's row agrees with the fold.

Each event has a `sequence` (1 for the opening), a `kind`, a `payload`, the `actor` who wrote it,
the server's time `at`, the `previous_hash` and its own `hash`. The payload holds what the server
established, not only what the client sent: identifiers, a correction's declared value and
candidates, the finding a confirmation creates.

| Kind | Written by | Payload |
|---|---|---|
| `opened` | `POST /v1/decisions/{id}/inspection` or `POST /v1/inspections/next` | `decision_id`, `declaration_id`, `declaration_version`, `office`, `control_type`, `taxonomy_version`, `settings_version`, `policy_version`, `reasons` (the keys of the reasons to check), `checklist` (item ids), `proposals`, `dropped` |
| `taken_over` | `…/take-over` | `reason`. The writer becomes the owner |
| `paused`, `resumed` | `…/pause`, `…/resume` | nothing |
| `pending_entered` | `…/pending` | `reason`, `note`, `expected_on` |
| `pending_left` | `…/resume` from `pending_external` | nothing |
| `time_note_added` | `…/events` | `note` |
| `correction_recorded` | `…/events` | `correction_id`, `path`, `line_no`, `declared`, `found`, `justification`, `candidates` |
| `correction_resolved` | `…/events` | `correction_id`, `resolution` (`kind`, `finding_id`, `justification`), `finding` |
| `correction_removed` | `…/events` | `correction_id`; the finding it created goes with it |
| `proposal_confirmed` | `…/events` | `proposal_id`, `finding` |
| `proposal_rejected` | `…/events` | `proposal_id`, `reason` |
| `findings_added` | `…/events` | `findings` (1 to 50) |
| `finding_updated` | `…/events` | `finding`, as it now is |
| `finding_removed` | `…/events` | `finding_id`; what proposed it is undecided again |
| `reason_checked` | `…/events` | `reason`, `answer` (`confirmed`, `not_confirmed`, `not_checked` or `null`) |
| `checklist_ticked` | `…/events` | `item`, `ticked` |
| `details_updated` | `…/events` | `changes`: only the details given |

The global audit log records only what changes who is responsible for an inspection: its opening
(`inspection.opened`, with what it was opened on and the hash of the first event) and a take-over
(`inspection.taken_over`, with the previous owner, the reason and the hash of the event), and, with
the report, its signing. Writing the draft never touches the audit log, so autosaves never wait for
its lock, which serialises every audited write.

**Optimistic concurrency.** Every write carries the `expected_sequence` the client last saw. If the
inspection has moved on (another tab, another device), the write is refused with
`409 inspection_changed` and `details: {"current_sequence": n}`; the client reloads and writes
again. Writes to one inspection are serialised by a lock on its row, so two writes can never both
take the same place in the chain.

## Ownership and offices

- **The owner writes.** An inspection is owned by the officer who opened it. Only the owner writes
  to it (`403 not_owner` otherwise), including pausing, resuming and pending.
- **Taking over.** Another officer may take it over, with a written reason (`…/take-over`). It is
  audited, and from then on only the new owner writes. An owner cannot take over their own
  inspection.
- **Delegated tokens never write.** Recording needs `outcomes:record`, which only the `verifier`
  role has and no delegated token carries. A delegated token reads inspections, with the owner and
  the writer of every event withheld (`null`).
- **Offices.** A token may carry an `office` claim (`PORTORIUM_OIDC_OFFICE_CLAIM`, `office` by
  default; `portorium dev-token --office` in development). When it does, the officer may open,
  take over and write only inspections of declarations lodged at that office
  (`403 outside_office`), and lists and "start next" are limited to it. **A token without the
  claim has no office restriction.** A claim that is present but is not an office code (a list, a
  number, a code with spaces) refuses the token, rather than lifting the restriction. A token an
  officer delegates carries the officer's office. Reading an inspection is not limited by office.

## Time

Opening, pausing, resuming, entering and leaving `pending_external` (and, later, signing) are
events timed by the server. `active_time(clock, until)` is a pure function: an inspection is active
while it is open, from opening, resuming or leaving `pending_external` until it is paused, sent to
`pending_external` or signed. The API returns it as `active_seconds`.

The officer may add a note about time (`time_note_added`) but never types a time: a client that
sends `at` is refused. Idle detection is planned for 0.3.

## Corrections

The officer corrects a field of the declaration or of a line, adds a line found but not declared, or
removes a declared line that was not found. The paths are those of the taxonomy's correction
mappings ([outcomes.md](outcomes.md#correction-mappings)).

```json
{"kind": "correction_recorded", "path": "line.customs_value", "line_no": 1, "found": "15000"}
```

- The **declared value is read from the declaration**, never taken from the client. The value
  found is text, and must be one the declaration could hold there (an amount, an HS code, a
  two-letter country). A correction that changes nothing is refused.
- `candidates_for_correction(snapshot, correction, taxonomy)` is pure. It ranks the finding types
  whose mappings match the path and the direction of the change: a mapping on the direction
  (`increase`, `decrease`) before one on any change, then in the taxonomy's order. Each candidate
  comes with the line and the values the correction fills in.
- **Adding a line** (`line.added`) takes a line number the declaration does not use, and proposes
  the types mapped on added lines (undeclared goods). **Removing a line** (`line.removed`) needs a
  written `justification` of at least ten characters; no other correction takes one.

The officer then resolves it with `correction_resolved`:

| `resolution` | Takes | Gives |
|---|---|---|
| `confirmed` | `type`, one of the candidates | A finding pre-filled from the correction, with those values locked |
| `other_type` | `type`, not one of the candidates | A finding with only the corrected line filled in |
| `administrative` | `justification`, at least ten characters | No finding |

Administrative corrections are kept, with their justification, and flagged by their resolution
kind, so analysts can count them: they are also a way to hide a finding. A correction stays
unresolved until it is resolved, which blocks signing. Removing the finding a correction created
makes it unresolved again.

## Automatic findings

A signal provider may propose findings with its answer
([plugins.md](plugins.md#proposed-findings)). They are stored in the decision's plugin-call
records. When the inspection opens, they are checked against the taxonomy in force and copied into
it as `proposals`, numbered `P1`, `P2`… in the order of the calls and of each answer, with the
plugin, its version and its model version.

What does not fit is dropped and recorded in `dropped`, with the plugin, the proposal's position in
its answer, its type, the field (or none, for the whole proposal) and the reason:

| `reason` | Dropped |
|---|---|
| `unknown_type` | The whole proposal: the taxonomy has no such type |
| `undeclared_field` | A pre-filled value for a field the type does not have |
| `invalid_value` | A pre-filled value that does not fit its field, a `line_no` given among the pre-fills, or a rationale with control characters |
| `no_such_line` | The line, when the declaration has no such line |
| `not_line_level` | The line, when the type is not about a line |

The officer **confirms** a proposal (`proposal_confirmed`), which creates a finding pre-filled from
it, those values locked; or **rejects** it with a reason (`proposal_rejected`). Each proposal is
decided once; a proposal still undecided blocks signing. Removing the finding a confirmation
created makes the proposal undecided again. Nothing a plugin proposes becomes a finding without
the officer.

## Findings

Every finding has a type from the taxonomy in force at opening, the type's default severity (the
officer may change it), field values checked against the type's fields, and a `line_no` for a
line-level type. A finding records:

- `provenance`: `correction` (with the correction), `automatic` (the proposal, plugin, plugin
  version and model version), `text_to_finding` (the suggestion; recorded by the core when the
  text-to-finding plugin arrives) or `officer`;
- `decision`: what the officer did, `confirmed` (what was proposed), `other_type` (another type
  than the correction proposed) or `added` (their own);
- `locked`: the fields its source filled in, which the officer cannot change;
- `left_for_risk_office`: fields the officer leaves for the risk office instead of filling them.

`findings_added` adds up to 50 findings at once. `finding_updated` replaces what the officer gave
(fields, line, severity, fields left); what is locked stays. Values are stored in one form whatever
the language: numbers and amounts as decimal strings (`"15000.50"`), dates as `YYYY-MM-DD`, enum
fields as one of their options, texts without control characters. A value that does not fit, a
field the type does not have, or a line on a type that is not about a line is refused
(`422 invalid_request`). Field values are strict: `true` is not a number.

## Reason checks, checklist and details

- **Reason checks.** For each reason of the officer view of the decision, the officer answers
  `confirmed`, `not_confirmed` or `not_checked`. Reasons are keyed `rule:<rule id>@<version>` or
  `signal:<plugin id>.<signal>`. They are **never pre-answered**: unanswered is `null`, and blocks
  signing, so the answers are independent evidence about the rule.
- **Checklist.** The checklist of the decision's control type, from the settings in force at
  opening. Ticks are stored; unticked items stay visible and are reported, without blocking.
- **Details** (`details_updated`, only the keys given change, `null` clears one):

| Detail | Rule |
|---|---|
| `control_performed` | A control type of the policy in force at opening |
| `scope` | One of the physical scopes the settings give the control performed |
| `scan` | `{"result": "clear" \| "anomaly" \| "not_conclusive", "note": …}`, entered by hand |
| `declarant_present`, `declarant_acknowledged` | Yes or no; an acknowledgement only when the declarant was present |
| `seals_broken`, `seals_applied` | Seal numbers, at most 100 each |
| `samples` | `{"reference", "description"}`, at most 50 |
| `documents_checked` | Positions in the declaration's `documents`, from 0, each once |
| `observations` | Text, at most 10,000 characters |
| `intelligence` | `{"category": <code>, "note": …}` |

## Problems and blockers

`problems(state, snapshot, taxonomy, settings)` is pure and lists what is still wrong with the
draft; `blockers(…)` keeps those that stand in the way of signing. A draft may be incomplete while
the officer works, so these are reported, not refused.

| `code` | Blocks | When |
|---|---|---|
| `finding_conflict` | yes | Two findings whose types conflict: per line between line-level types when both have a line, per inspection otherwise |
| `field_missing` | yes | A required field (or the line) is neither filled in nor left for the risk office |
| `line_unknown` | yes | A finding is about a line that is neither declared nor added by a correction |
| `correction_unresolved` | yes | A correction proposes no finding and is not administrative |
| `proposal_undecided` | yes | An automatic finding is neither confirmed nor rejected |
| `reason_unanswered` | yes | A reason check is unanswered |
| `control_performed_missing` | yes | The control performed is not given |
| `scope_invalid` | yes | The scope is not one of the control performed (after the control was changed) |
| `checklist_unticked` | no | A checklist item is not ticked |

Each problem has a `code`, `blocking`, a `message`, `about` (the findings, corrections, proposals,
reasons or checklist items concerned) and `field`.

## Waiting list and "start next"

`GET /v1/inspections?status=waiting&office=…` lists the decisions waiting for an inspection: their
control type is neither their policy's default nor `none`, they have no inspection yet, and they
were lodged at the office asked for (the caller's own, when their token names one). They come
**oldest first, without reasons or any count of them** ([ADR 0013](adr/0013-officer-view-not-labelled.md)):
nothing in the list tells a declaration with no reason from one with several. Every version of a
declaration that was decided with a control waits on its own.

`POST /v1/inspections/next` opens an inspection on the oldest waiting decision for the caller, so
that random checks cannot be left for last. Two officers starting at once never get the same
declaration: on PostgreSQL the candidate row is locked with `SELECT … FOR UPDATE SKIP LOCKED`, and
a decision another officer opened between the search and the lock is passed over. SQLite has a
single writer. When nothing waits, the answer is `404 nothing_waiting`.

`status=open`, `paused` or `pending_external` lists the inspections in that status, oldest opened
first. Every item has the same shape: the decision (`decision_id`, `declaration_id`,
`declaration_version`, `office`, `decided_at`, `channel`, `control_type`) and its `inspection`
(`id`, `status`, `owner`, `opened_at`, `updated_at`, `sequence`), or `null` while it waits. Lists
are paged with `limit` (1 to 200, 50 by default) and `offset`.

## API

| Route | Permission | Does |
|---|---|---|
| `POST /v1/decisions/{id}/inspection` | `outcomes:record` | Open an inspection on a decision (`201`) |
| `POST /v1/inspections/next` | `outcomes:record` | Open one on the oldest waiting decision (`201`) |
| `GET /v1/inspections` | `outcomes:read` | The lists |
| `GET /v1/inspections/{id}` | `outcomes:read` | The inspection: its draft, problems, blockers and `sequence` |
| `GET /v1/inspections/{id}/events` | `outcomes:read` | Its chain, with `meta.valid` and `meta.first_invalid_sequence` |
| `POST /v1/inspections/{id}/events` | `outcomes:record` | Write the draft: `{"expected_sequence", "event": {"kind", …}}` |
| `POST /v1/inspections/{id}/take-over` | `outcomes:record` | `{"expected_sequence", "reason"}` |
| `POST /v1/inspections/{id}/pause` | `outcomes:record` | `{"expected_sequence"}` |
| `POST /v1/inspections/{id}/resume` | `outcomes:record` | `{"expected_sequence"}`, from `paused` or `pending_external` |
| `POST /v1/inspections/{id}/pending` | `outcomes:record` | `{"expected_sequence", "reason", "note", "expected_on"}` |

Content goes through one route, `…/events`, with a typed event; the lifecycle has one route per
action. Every write answers `200` with the inspection as it now is, including its new `sequence`.

```http
POST /v1/inspections/5b2e…/events
Authorization: Bearer <officer token>

{"expected_sequence": 1,
 "event": {"kind": "correction_recorded", "path": "line.customs_value", "line_no": 1, "found": "15000"}}
```

```json
{
  "data": {
    "id": "5b2e…",
    "decision_id": "594f…",
    "status": "open",
    "owner": "officer-flo",
    "sequence": 2,
    "active_seconds": 240,
    "decision": {"channel": "orange", "control_type": "documentary", "reasons": ["…"], "services_unavailable": []},
    "draft": {
      "corrections": [
        {"id": "C1", "path": "line.customs_value", "line_no": 1, "declared": "10000", "found": "15000",
         "justification": null, "resolution": null,
         "candidates": [{"type": "VAL.001", "rank": 1, "line_no": 1,
                         "prefill": {"declared_value": "10000", "found_value": "15000"}}]}
      ],
      "findings": [], "proposals": [], "dropped": [],
      "reason_checks": [{"reason": "rule:R-66B5AAC9E7@1", "answer": null}],
      "checklist": [{"item": "invoice", "ticked": false}],
      "details": {"control_performed": null, "…": "…"},
      "pending": null, "time_notes": []
    },
    "problems": [{"code": "correction_unresolved", "blocking": true, "about": ["C1"], "…": "…"}],
    "blockers": ["…"]
  },
  "error": null,
  "meta": null
}
```

**An inspection never reveals the draw.** It embeds the officer view of its decision (the outcome,
the reasons, the services that failed), never the full view, whoever reads it: no baseline, basis,
random draw or reason's recommendation. Tests check every inspection response against the same
denylist as the officer view, and that two inspections whose decisions differ only by the draw give
the same responses once identifiers, hashes and times are masked.

Errors use the usual envelope: `403 forbidden`, `not_owner` or `outside_office`; `404 not_found` or
`nothing_waiting`; `409 inspection_exists` (with the `inspection_id`), `inspection_changed` (with
the `current_sequence`), `inspection_not_open`, `inspection_unreadable`, `no_active_taxonomy`,
`no_active_settings` or `no_active_policy`; `422 invalid_request`.

## Storage and integrity

Migration 0005 adds two tables.

| Table | Holds |
|---|---|
| `inspections` | One row per inspection: `id`, `decision_id`, `declaration_id`, `declaration_version`, `office`, `status`, `owner`, `opened_at`, `updated_at`, `closed_at`, `taxonomy_version`, `settings_version`, `policy_version`, and the head of its chain, `last_sequence` and `last_hash`. A partial unique index allows one unsigned inspection per decision |
| `inspection_events` | The events, keyed by `(inspection_id, sequence)`: `kind`, `payload`, `actor`, `at`, `previous_hash`, `hash` |

An event's hash is the SHA-256 of the canonical JSON of its inspection, sequence, kind, payload,
actor, time and the previous event's hash (`portorium/canonical.py`). The first event follows the
hash `000…0`. `verify_chain` is pure: the events must be numbered from 1 without a gap, each must
name the hash of the one before and match its own content. An inspection whose chain does not
verify, does not fold or disagrees with its row answers `409 inspection_unreadable` and is logged
for an operator; the events route still returns the chain, with where it breaks.

On PostgreSQL, triggers refuse:

- creating an inspection other than `open` with no event (`last_sequence` 0, `last_hash` `000…0`,
  no `closed_at`);
- changing what an inspection was opened on (its identifiers, office, opening time and versions);
- changing an inspection without appending an event: its head only moves forward, and only to the
  last event stored;
- any change to a signed inspection, and any event added to one;
- an event that does not follow the last one or does not name its hash;
- updating, deleting or truncating inspections or their events.

CHECK constraints hold even with the triggers switched off: a known status, `closed_at` only on a
signed inspection, and sequences that are not negative. As for every trigger, a role that owns the
tables can remove them; see `SECURITY.md`. The service's database role needs `SELECT`, `INSERT`
and `UPDATE` on `inspections` and `SELECT` and `INSERT` on `inspection_events`. Opening locks the
decision's row (`SELECT … FOR UPDATE`), which on PostgreSQL needs `UPDATE` on at least one column of
`decisions`, for example `GRANT UPDATE (id) ON decisions`; the triggers still refuse every update
of a decision.
