# Inspections

An inspection records what an officer found when a declaration was controlled. This document
describes the **draft**: how an inspection is opened, owned, timed and written, where its findings
come from, and what the server checks. Signing the draft into a report, the report's signature, its
verification and its revisions are in [reports.md](reports.md); the decision to record outcomes
this way is [ADR 0006](adr/0006-outcomes-as-append-only-revisions.md).

The implementation is in [`src/portorium/inspections/`](../src/portorium/inspections/). The kernel
is pure: `events.py` (the typed events), `reducer.py` and `drafting.py` (the fold), `commands.py`,
`corrections.py`, `resolutions.py`, `findings.py`, `details.py`, `opening.py`, `fitting.py` and
`suggestions.py` (what the server makes of a request), `checks.py` (problems and blockers),
`clock.py` (active time), `chain.py` (the hash chain) and `values.py`. `service.py`, `starting.py`,
`suggesting.py`, `lists.py`, `api.py`, `views.py` and `orm.py` hold the database and the API.

## Contents

- [The lifecycle](#the-lifecycle)
- [What an inspection is of](#what-an-inspection-is-of)
- [Events](#events)
- [Ownership and offices](#ownership-and-offices)
- [Time](#time)
- [Corrections](#corrections)
- [Automatic findings](#automatic-findings)
- [Suggestions](#suggestions)
- [Findings](#findings)
- [Reason checks, checklist and details](#reason-checks-checklist-and-details)
- [Problems and blockers](#problems-and-blockers)
- [The result](#the-result)
- [Signing and revisions](#signing-and-revisions)
- [Waiting list and "start next"](#waiting-list-and-start-next)
- [API](#api)
- [Storage and integrity](#storage-and-integrity)

## The lifecycle

```mermaid
stateDiagram-v2
    [*] --> open: opened (audited)
    [*] --> open: opened as a revision of a signed report (audited)
    open --> paused: pause
    paused --> open: resume
    open --> pending_external: pending
    pending_external --> open: resume
    open --> signed: sign, with the report (audited)
```

An inspection is of a declaration (see [below](#what-an-inspection-is-of)). A declaration has **at
most one inspection being drafted** (not signed) at a time; the database enforces it with a partial
unique index. Opening records what was in force: the active finding taxonomy, the active settings
and the active policy. Opening needs an active taxonomy (`409 no_active_taxonomy`) and active
settings (`409 no_active_settings`), since findings are typed by the one and the checklist comes
from the other.

- `open`: the officer writes the draft.
- `paused`: the officer stopped; nothing can be written until they resume.
- `pending_external`: the inspection waits for something outside it, with a reason
  (`laboratory_analysis`, `origin_verification`, `valuation_query` or `other`, which needs a
  note) and an expected date. Resuming returns it to `open`.
- `signed`: set when the draft is signed into a report ([reports.md](reports.md)). A signed
  inspection never changes; a correction is a new draft, the next revision.

Taking over keeps the status: an officer can take over a paused or pending inspection.

## What an inspection is of

An inspection is of a **declaration**, whatever the number of its versions:

- it is opened on the declaration's **latest decided version** (`decision_id`,
  `declaration_version`), whose snapshot corrections are read against and whose signal providers'
  proposals it copies;
- it follows the declaration's **controlling decision** (`controlling_decision_id`). When a
  standing holds the latest version ([ADR 0015](adr/0015-a-control-once-ordered-stands.md)), that
  is the latest: it carries every control its lower versions were given, in its own policy's
  order. Otherwise (versions decided before 0.2, which an amendment could lower) it is the
  strictest control outcome among the versions so far, the highest channel by the rank its policy
  gives it, ties going to the latest version. Its instruction and its checklist are that
  decision's. So an amendment can never lower the control an officer is told to perform, and the
  officer always works on the current declaration;
- its **reasons** are those of every version up to the one it is opened on, oldest version first,
  each once (by its key), and a standing last. With version 1 sent to red by a rule and version 2
  amended out of it, version 2 is held at red; the inspection is opened on version 2, follows it,
  is told red, and checks the rule that fired on version 1. The standing ("control stands since
  version 1") is shown, not checked: it names nothing to verify on the goods. If version 1 was a
  mistake that version 2 corrected, the control order still stands; the officer may sign the
  inspection `not_performed` with its reason, which is audited and counted as non-response;
- a version decided while the inspection is open is reported as `newer_version_decided`. It does
  not block signing; the report will name the version inspected.

**How it was opened** is recorded in `opening`, and in the audit entry of the opening:

- `via: "next"`: with "start next", the oldest declaration waiting (below);
- `via: "direct"`: on a declaration the officer chose, `POST /v1/decisions/{id}/inspection` with
  any version's decision. This needs a `reason`: `declarant_present`, `urgent_cargo`,
  `supervisor_instruction`, or `other` with a `note` (ADR 0013). Analysts will compare direct
  openings on declarations with reasons and on declarations without (P4), since choosing which
  declaration to inspect is how a random check could be left aside;
- `officer_initiated: true` when no version of the declaration was controlled: the officer
  chose to inspect a declaration the decisions did not send to control. Such a declaration never
  waits, so it can only be opened directly;
- `via: "newer_controlled_version"`: an opening of a declaration whose inspection is signed,
  directly or with "start next", allowed only because a controlled version was decided after the
  version its last report inspected. It is the next revision of the report
  ([reports.md](reports.md#revisions)).

A version is **controlled** when its outcome calls for an inspection (a control type that is
neither its policy's default nor `none`) and its own outcome, before a standing held it, did too.
A version held at a lower version's control asks for no new inspection: the signed report
discharges that control, and the decision never depends on reports.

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
| `opened` | `POST /v1/decisions/{id}/inspection` or `POST /v1/inspections/next` | `decision_id`, `controlling_decision_id`, `declaration_id`, `declaration_version`, `office`, `control_type` (the controlling decision's), `taxonomy_version`, `settings_version`, `policy_version`, `opening` (`via`, `reason`, `note`, `officer_initiated`), `reasons` (the keys of the reasons to check: every version's rule and signal reasons, never the standing), `checklist` (item ids), `proposals`, `dropped`, and `revision` and `revises` (1 and `null`, except when a newer controlled version is inspected) |
| `opened_as_revision` | `POST /v1/reports/{id}/revise` | What the report it corrects was of (as `opened`, with its `opening`), `revision` (2 or more), `revises` (`report_id`, `report_sha256`, `reason`) and `draft`, the report's frozen draft |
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
| `proposal_reopened` | `…/events` | `proposal_id`; a rejected proposal is undecided again |
| `suggestion_recorded` | `…/suggest` | `suggestion_id` (`S1`, `S2`…), `text`, `locale`, `plugin_id`, `plugin_version`, `source`, `model_version`, `fallback_reason`, `fallback_detail`, `status`, `duration_ms`, `error`, `candidates`, `dropped` ([Suggestions](#suggestions)) |
| `findings_added` | `…/events` | `findings` (1 to 50) |
| `finding_updated` | `…/events` | `finding`, as it now is |
| `finding_removed` | `…/events` | `finding_id`; what proposed it is undecided again |
| `reason_checked` | `…/events` | `reason`, `answer` (`confirmed`, `not_confirmed`, `not_checked` or `null`) |
| `checklist_ticked` | `…/events` | `item`, `ticked` |
| `details_updated` | `…/events` | `changes`: only the details given |
| `outcome_declared` | `…/events` | `outcome`: `{"result", "reason", "note"}`, or `null` to let the findings give the result |
| `signed` | `…/sign` | `report_id`, `revision`. The last event |

The global audit log records only what changes who is responsible for an inspection: its opening
(`inspection.opened`, with what it was opened on, `via`, the `reason` and `note` of a direct
opening, and `event_sha256`, the hash of the first event), the opening of a revision
(`inspection.revision_opened`, with the report it corrects, its hash and the reason), a take-over
(`inspection.taken_over`, with the previous owner, the reason and the hash of the event), and its
signing (`inspection.signed`, with the report's and the frozen inputs' hashes and the chain's
head). Reading an inspection checks that its first event, every take-over and its `signed` event
are the events those entries name. Writing the draft never touches the audit log, so autosaves never
wait for its lock, which serialises every audited write.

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
  default; `portorium dev-token --office` in development). When it does, the officer may open
  inspections only of declarations at that office (`403 outside_office`); an inspection of
  another office is not found (`404 not_found`), to read, take over or write; and lists and
  "start next" are limited to the office. **A token without the claim has no office
  restriction.**
- **Where a declaration is.** A declaration is at the office of its latest decided version, on
  every route: the waiting list, "start next", direct opening, and reading and searching
  declarations and decisions. An amendment that names another office moves it there, and it
  waits there in its turn, since its first controlled version. An inspection already being
  drafted is at the office it was opened at, and stays there with its owner, as its report
  does. "Start next" passes over a declaration it cannot open (one whose stored snapshot no
  longer reads, or that is not where the list said), logs it for an operator, and serves the
  next one: one item never blocks an office's queue. A claim that is present but is not an office code (a list, a number, a code with
  spaces) refuses the token, rather than lifting the restriction. A token an officer delegates
  carries the officer's office.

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
  two-letter country). A correction that changes nothing is refused. Amounts are stored like
  finding values (see [Findings](#findings)): `"15000.00"` is kept as `"15000"`.
- **One live correction per place.** A second correction of the same path on the same line, or of
  the same declaration field, is refused with `409 correction_exists` and the `correction_id` of
  the live one: remove it (`correction_removed`) to record another. Adding or removing the same
  line twice is the same case.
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
| `undeclared_field` (again) | A `line_no` given among the pre-fills: the line goes in the proposal's own `line_no` |
| `invalid_value` | A pre-filled value that does not fit its field, such as a number out of bounds, or a rationale with control characters |
| `no_such_line` | The line, when the declaration has no such line |
| `not_line_level` | The line, when the type is not about a line |

The officer **confirms** a proposal (`proposal_confirmed`), which creates a finding pre-filled from
it, those values locked; or **rejects** it with a reason (`proposal_rejected`). A proposal still
undecided blocks signing. Either decision can be undone: removing the finding a confirmation
created, or reopening a rejected proposal (`proposal_reopened`), makes it undecided again. Nothing
a plugin proposes becomes a finding without the officer.

## Suggestions

An officer writes one sentence about what the inspection found, and the core asks the
text-to-finding plugin which finding types it describes
([plugins.md](plugins.md#text-to-finding), [ADR 0009](adr/0009-assistant-protocol.md)):

```http
POST /v1/inspections/5b2e…/suggest
Authorization: Bearer <officer token>

{"expected_sequence": 6, "text": "2 cartons de moins que déclaré sur l'article 1", "locale": "fr"}
```

- **It is a write.** Only the owner of an `open` inspection asks (`403 not_owner`; a paused or
  pending inspection is `409 inspection_not_open`), with `outcomes:record`, within their office,
  having seen its last event (`409 inspection_changed`). `text` is 1 to 1,000 characters of
  officer text (no control or bidirectional characters), `locale` a BCP 47 tag.
- **The core asks, never the client.** It finds the one enabled plugin that serves text to finding
  (`409 text_to_finding_unavailable` with none, `409 text_to_finding_ambiguous` with several; then
  nothing is called or recorded), builds the request from the inspection (the findings list it was
  opened with and its hash, the snapshot's lines, the rule and signal reasons the inspection
  shows), and calls it
  with a service token. No database connection is held while the plugin answers.
- **It is limited per officer.** An officer may ask at most `PORTORIUM_SUGGEST_PER_MINUTE` times
  in any minute (20 by default), since each request can spend a model's budget; the next one is
  refused with `429 too_many_suggestions` and a `Retry-After` header, and nothing is called or
  recorded. The count is kept in each process: with several instances, an officer may ask that
  many times per instance. A refused request does not count.
- **It checks the answer** against that findings list, with the same checks as automatic
  findings: a candidate of an unknown type or without the contract's shape is dropped, and so are
  pre-filled values for fields the type does not declare or that do not fit, a line the
  declaration does not have or on a type not about a line, and matched terms that are not plain
  text. Everything dropped is noted with the candidate's position.
- **It records the exchange** as one event, `suggestion_recorded`, appended under the
  `expected_sequence` given: `suggestion_id` (`S1`, `S2`…, in order, never reused, carried into a
  revision), the `text` and `locale`, the `plugin_id` and its manifest `plugin_version`, `source`
  (`model` or `heuristic`), `model_version`, `fallback_reason` (`other` for a reason the contract
  does not list, with the plugin's value in `fallback_detail`), the call's `status` (`ok`,
  `timeout`, `error`, `invalid_response`), `duration_ms` and `error`, the `candidates` kept (type,
  confidence, matched terms, canonical pre-fills, line) and what was `dropped`. The officer's text
  belongs to the inspection's record and is frozen with its report.
- **A failed call is recorded too,** and answered `200` with no candidates and its `status`, so the
  console can say there is no suggestion. A plugin that could not be called (its host left the
  allowlist, or its stored manifest no longer validates) is recorded the same way, with status
  `error` and the reason, and so is a request too large for the plugin even with the
  declaration's first 20 lines (`request_too_large`).
- **The answer** is `{"sequence", "suggestion"}`: the inspection's new last event, and the
  suggestion as recorded.
- **A client must hold its own writes while a suggestion is pending.** The core holds no lock and
  no database connection while the plugin answers (up to its `timeout_ms`), so another write to the
  inspection meanwhile, from the same console or another tab, goes through. The suggestion is then
  refused like any write that has not seen the last event (`409 inspection_changed`), and **no
  record of it is kept, although the officer's sentence has already left the core** for the
  plugin. The console must therefore queue its autosaves and other writes until the suggestion
  answers, then write with the new `sequence`.

**Using a candidate.** Nothing a suggestion proposes is a finding until the officer adds it, with
`findings_added` naming the candidate:

```json
{"kind": "findings_added", "findings": [{"type": "QTY.001",
  "suggestion": {"suggestion_id": "S1", "candidate": 0}, "fields": {"comment": "Counted twice."}}]}
```

The finding takes the candidate's type (another type is refused: add it as the officer's own), its
line and its pre-fills, which are **locked** like those of other sources; the officer fills in the
rest. Its `provenance` is `{"source": "text_to_finding", "suggestion_id": "S1", "candidate": 0}`
and its `decision` `confirmed`. The reducer refuses a suggestion or a candidate the inspection
does not hold, a type other than the candidate's, and a candidate that is already a finding;
removing that finding frees it. A suggestion never blocks signing, and its candidates need no
decision.

## Findings

Every finding has a type from the taxonomy in force at opening, the type's default severity (the
officer may change it), field values checked against the type's fields, and a `line_no` for a
line-level type. A finding records:

- `provenance`: `correction` (with the correction), `automatic` (the proposal, plugin, plugin
  version and model version), `text_to_finding` (the `suggestion_id` and the `candidate`'s
  position in it) or `officer`;
- `decision`: what the officer did, `confirmed` (what was proposed), `other_type` (another type
  than the correction proposed) or `added` (their own);
- `locked`: the fields its source filled in, which the officer cannot change;
- `left_for_risk_office`: fields the officer leaves for the risk office instead of filling them.

`findings_added` adds up to 50 findings at once, each the officer's own or a suggested candidate
([above](#suggestions)). `finding_updated` replaces what the officer gave
(fields, line, severity, fields left); what is locked stays. Values are stored in one form whatever
the language: numbers and amounts as decimal strings without exponent or trailing zero
(`"15000.5"`, `"0"` for zero), dates as `YYYY-MM-DD`, enum fields as one of their options, texts
without control characters. A number has at most 20 digits, of which at most 4 after the point;
it is bounded before anything is computed from it, so `"1E+999999999"` is refused at once. An
amount is not negative, not even `"-0"`. A value that does not fit, a field the type does not
have, or a line on a type that is not about a line is refused (`422 invalid_request`). Field
values are strict: `true` is not a number.

## Reason checks, checklist and details

- **Reason checks.** For each rule and signal reason the inspection shows (every version's, up to
  the one it is on), the officer answers
  `confirmed`, `not_confirmed` or `not_checked`. Reasons are keyed `rule:<rule id>@<version>` or
  `signal:<plugin id>.<signal>`. They are **never pre-answered**: unanswered is `null`, and blocks
  signing, so the answers are independent evidence about the rule.
- **Checklist.** The checklist of the controlling decision's control type, from the settings in
  force at opening. Ticks are stored; unticked items stay visible and are reported, without
  blocking.
- **Details** (`details_updated`): only the keys given change. `null` clears a single value
  (`scope`, `scan`, `observations`…); a list (`seals_broken`, `samples`, `documents_checked`…) is
  cleared with `[]`, and `null` is refused for it.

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
| `intelligence` | `{"category": <code>, "note": …}`; the category is one of the intelligence categories of the settings in force at opening ([settings.md](settings.md#intelligence-categories)). Settings without categories mean no intelligence signal |

## Problems and blockers

`problems(state, snapshot, taxonomy, settings, newest_version)` is pure and lists what is still wrong with the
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
| `not_performed_with_evidence` | yes | The officer declared the inspection not performed, and it has a finding, a correction, a reason answered `confirmed` or `not_confirmed`, or a ticked checklist item (`about` lists them) |
| `inconclusive_with_infraction` | yes | The officer declared the inspection inconclusive, and a finding is of an infraction type |
| `checklist_unticked` | no | A checklist item is not ticked |
| `newer_version_decided` | no | A version of the declaration was decided after the inspection opened |

Each problem has a `code`, `blocking`, a `message`, `about` (the findings, corrections, proposals,
reasons or checklist items concerned) and `field`.

## The result

The result is derived from the accepted findings when signing (`irregularity` if any is of an
infraction type, otherwise `compliant`), unless the officer declares it with `outcome_declared`:
`inconclusive` (`insufficient_evidence`, `analysis_inconclusive` or `other`) or `not_performed`
(`goods_unavailable`, `declaration_cancelled`, `unsafe_conditions` or `other`), always with a note.
`{"kind": "outcome_declared", "outcome": null}` withdraws the choice. An inspection not performed
carries no evidence of one, and an inconclusive one no infraction (the two blockers above). See
[reports.md](reports.md#the-result), which also defines material findings.

## Signing and revisions

`POST /v1/inspections/{id}/sign` with `{"expected_sequence"}` signs the draft into a report: only
its owner, only an open inspection, only when no problem blocks it (`409 inspection_blocked` lists
them). It appends the last event, `signed`, writes the report, moves the inspection to `signed`
with `closed_at`, and is audited, in one transaction. A signed inspection reads with its
`report_id` and takes no more events.

A declaration is inspected once: opening another inspection of a declaration whose inspection is
signed answers `409 report_exists` with the `report_id`, unless a controlled version (above) was
decided after the version its last report inspected, which is then inspected as the next
revision (`via: "newer_controlled_version"`). A correction is a revision:
`POST /v1/reports/{id}/revise` opens a new draft of the declaration's inspection, `revision` n + 1,
whose first event `opened_as_revision` carries the draft of the report it corrects (`revises`);
signing it gives the next revision of the report. The partial unique index on unsigned inspections
allows that draft while earlier revisions are signed. See [reports.md](reports.md).

## Waiting list and "start next"

`GET /v1/inspections?status=waiting&office=…` lists the **declarations** waiting for an
inspection, one item each. A declaration waits when one of its decided versions is controlled (its
outcome, and its own outcome before a standing held it, are a control type that is neither its
policy's default nor `none`) and no report covers it, it has no inspection being drafted, and it
is at the office asked for (the caller's own, when their token names one): its latest version was
lodged there. A report covers
the version it inspected and every earlier one. It waits since its first such version
(`waiting_since`), so amending it does not send it to the back.
Items come **oldest first, without reasons or any count of them**
([ADR 0013](adr/0013-officer-view-not-labelled.md)): nothing in the list tells a declaration with
no reason from one with several.

**A newer controlled version.** A declaration whose inspection is signed waits again when a
controlled version is decided after the version its last report inspected (an amendment drawn into
the control group, or sent to control by a rule). A version only held at the control already
reported does not bring it back. It waits since that
version, and "start next" opens it as the next revision of the report, with
`opening.via: "newer_controlled_version"`, as a direct opening does
([reports.md](reports.md#revisions)). So such a version cannot be left aside either.

`POST /v1/inspections/next` opens an inspection of the oldest waiting declaration for the caller,
so that random checks cannot be left for last. Two officers starting at once never get the same
declaration: the row of the version it waits since is locked with `SELECT … FOR NO KEY UPDATE
SKIP LOCKED` on PostgreSQL, and a direct opening locks the same row. A declaration another officer
opened, or signed, between the search and the lock is passed over, until none is left. SQLite has
a single writer. When nothing waits, the answer is `404 nothing_waiting`.

`status=open`, `paused` or `pending_external` lists the inspections in that status, oldest opened
first; with `mine=true`, only those the caller owns (an officer's own work, which needs no other
filter). Nothing waiting has an owner, so `mine` with `status=waiting` is `422 invalid_request`. Every item has the same shape: the declaration (`declaration_id`, `declaration_version`,
`decision_id`, `office`, `decided_at`, `waiting_since`, and the `channel` and `control_type` of
its strictest outcome, or of the decision the inspection follows, with the `channel_rank` that
channel has in its policy, from which the console colours it) and its `inspection` (`id`,
`status`, `owner`, `opened_at`, `updated_at`, `sequence`), or `null` while it waits. Lists are
paged with `limit` (1 to 200, 50 by default) and `offset`.

The waiting query reads one row per waiting declaration, its first controlled version, through
partial indexes that leave out decisions without control (most of them): one on `decided_at`, and
on PostgreSQL one on the declaration's office and `decided_at` for the list of one office. A
declaration amended to another office is found at it from its latest version, which a standing
holds, through a partial index on the office of held versions (migration 0009), which are few.
One decided before 0.2 was not held: if its latest version had no control and was lodged at
another office than the version it waits since, it stays listed at the earlier office, where
"start next" passes it over; it can be opened directly at its new office. A list
still passes over the declarations of that office already inspected, oldest first; that cost grows
with the office's history of controlled declarations, not with all decisions. A queue table would
remove it, at the price of a write in the decision path; it is not needed yet.

## API

| Route | Permission | Does |
|---|---|---|
| `POST /v1/decisions/{id}/inspection` | `outcomes:record` | Open an inspection of that decision's declaration, on its latest version: `{"reason", "note"}` (`201`) |
| `POST /v1/inspections/next` | `outcomes:record` | Open one of the oldest waiting declaration (`201`) |
| `GET /v1/inspections` | `outcomes:read` | The lists |
| `GET /v1/inspections/{id}` | `outcomes:read` | The inspection: its draft, problems, blockers and `sequence` |
| `GET /v1/inspections/{id}/events` | `outcomes:read` | Its chain, with `meta.valid` and `meta.first_invalid_sequence` |
| `POST /v1/inspections/{id}/events` | `outcomes:record` | Write the draft: `{"expected_sequence", "event": {"kind", …}}` |
| `POST /v1/inspections/{id}/take-over` | `outcomes:record` | `{"expected_sequence", "reason"}` |
| `POST /v1/inspections/{id}/pause` | `outcomes:record` | `{"expected_sequence"}` |
| `POST /v1/inspections/{id}/resume` | `outcomes:record` | `{"expected_sequence"}`, from `paused` or `pending_external` |
| `POST /v1/inspections/{id}/pending` | `outcomes:record` | `{"expected_sequence", "reason", "note", "expected_on"}` |
| `POST /v1/inspections/{id}/suggest` | `outcomes:record` | `{"expected_sequence", "text", "locale"}`: ask the text-to-finding plugin; the exchange is recorded ([Suggestions](#suggestions)) |
| `POST /v1/inspections/{id}/sign` | `outcomes:record` | `{"expected_sequence"}`: sign into a report (`201`, the report); see [reports.md](reports.md) |

Content goes through one route, `…/events`, with a typed event; the lifecycle has one route per
action, and a suggestion has its own, since the server writes its event. Every write answers `200`
with the inspection as it now is, including its new `sequence`, except `…/suggest`, which answers
with the new `sequence` and the suggestion.
An inspection also carries its `revision` (1 for a first draft), what it `revises` (a revision's
report, hash and reason) and, once signed, its `report_id`; its draft carries the declared
`outcome`. Its `decision` is the officer view it follows, with the `channel_rank` of that
channel in its policy; each of its reasons says `from_version`, the version whose decision first
gave it (a reason from version 1 carries version 1's values, though the inspection is on a later
version), and `key`, the key of its check in `draft.reason_checks`. Only reads carry these: the
events, the report's frozen inputs and what is sent to plugins are unchanged.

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
    "controlling_decision_id": "594f…",
    "declaration_version": 1,
    "status": "open",
    "owner": "officer-flo",
    "sequence": 2,
    "active_seconds": 240,
    "opening": {"via": "next", "reason": null, "note": null, "officer_initiated": false},
    "decision": {"channel": "orange", "control_type": "documentary", "channel_rank": {"rank": 1, "highest": 2},
                 "reasons": [{"kind": "rule", "…": "…", "key": "rule:R-66B5AAC9E7@1", "from_version": 1}], "services_unavailable": []},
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

**An inspection never reveals the draw.** It embeds the officer view of its controlling decision
(the outcome, the reasons of every version, the services that failed), never the full view,
whoever reads it: no baseline, basis, random draw or reason's recommendation. Tests check every
inspection response against the same denylist as the officer view, and that two inspections whose
decisions differ only by the draw give the same responses once identifiers, hashes and times are
masked.

Errors use the usual envelope: `403 forbidden`, `not_owner` or `outside_office`; `404 not_found` or
`nothing_waiting`; `409 inspection_exists` (with the `inspection_id`), `inspection_changed` (with
the `current_sequence`), `correction_exists` (with the `correction_id`), `report_exists` (with the
`report_id`), `inspection_blocked` (with the blockers), `inspection_not_open`,
`inspection_unreadable`, `no_active_taxonomy`, `no_active_settings` or `no_active_policy`;
`422 invalid_request`.

## Storage and integrity

Migration 0005 adds two tables; migration 0006 adds the reports ([reports.md](reports.md#storage-and-integrity)).

| Table | Holds |
|---|---|
| `inspections` | One row per inspection: `id`, `decision_id` (the version it is on), `controlling_decision_id`, `declaration_id`, `declaration_version`, `office`, `status`, `owner`, `opened_at`, `updated_at`, `closed_at`, `taxonomy_version`, `settings_version`, `policy_version`, and the head of its chain, `last_sequence` and `last_hash`. A partial unique index allows one unsigned inspection per declaration; another indexes `(declaration_id, declaration_version)` |
| `inspection_events` | The events, keyed by `(inspection_id, sequence)`: `kind`, `payload`, `actor`, `at`, `previous_hash`, `hash` |

An event's hash is the SHA-256 of the canonical JSON of its inspection, sequence, kind, payload,
actor, time and the previous event's hash (`portorium/canonical.py`). The first event follows the
hash `000…0`. `verify_chain` is pure: the events must be numbered from 1 without a gap, each must
name the hash of the one before and match its own content; `chain_status` also requires the chain
to end exactly at the inspection's head (`last_sequence`, `last_hash`), so an event stored past the
head, or a tail removed behind it, is reported where it starts. Reading an inspection also checks
that its first event, every take-over and its `signed` event are the events whose hashes the audit
log recorded. An inspection that fails any of these, does not fold or disagrees with its row answers
`409 inspection_unreadable` and is logged for an operator; the events route still returns the
chain, with `meta.valid` and `meta.first_invalid_sequence`.

**Before signing, the chain proves order and integrity, not authorship.** Its hashes are not
keyed: whoever can write the tables with the service's role can append an event in the owner's
name, chain it and move the head, and the draft reads. What cannot pass unseen is changing or
removing an event already written, rewriting the chain from its start, or a take-over without its
audit entry. Signing puts the head of the chain in the report, signs the report's hash with the
platform key and records it in the audit log, which binds the whole draft.

On PostgreSQL, triggers refuse:

- creating an inspection other than `open` with no event (`last_sequence` 0, `last_hash` `000…0`,
  no `closed_at`);
- changing what an inspection was opened on (its identifiers, its two decisions, office, opening
  time and versions);
- changing an inspection without appending an event: its head only moves forward, and only to the
  last event stored;
- any change to a signed inspection, and any event added to one;
- moving an inspection to `signed` other than from `open`, without `closed_at`, or without its
  report at the same head (migration 0006);
- an event that does not follow the last one or does not name its hash;
- updating, deleting or truncating inspections or their events.

CHECK constraints hold even with the triggers switched off: a known status, `closed_at` only and
always on a signed inspection (the second since 0006), and sequences that are not negative. As for every trigger, a role that owns the
tables can remove them; see `SECURITY.md`.

**Grants.** Run the service as a role that owns nothing. For inspections it needs:

| Table | Grants |
|---|---|
| `inspections` | `SELECT`, `INSERT`, `UPDATE` |
| `inspection_events` | `SELECT`, `INSERT` |
| `inspection_reports` | `SELECT`, `INSERT` |
| `decisions` | `SELECT`, and `UPDATE (id)` |
| `audit_log` | `SELECT`, `INSERT` |
| `audit_head` | `SELECT`, `UPDATE` |
| `policy_versions`, `taxonomy_versions`, `settings_versions` | `SELECT` |

with `USAGE` on the schema. Opening locks a decision row with `SELECT … FOR NO KEY UPDATE`, the
weakest lock that keeps two openings of a declaration apart. PostgreSQL allows every row lock only
to a role with `UPDATE` on at least one column of the table, hence `UPDATE (id)` on `decisions`;
the triggers still refuse every update of a decision. Revising a report locks its signed
inspection's row the same way, which the `UPDATE` grant on `inspections` allows.
`tests/api/test_inspection_grants.py` opens, starts, writes, signs, revises and verifies as such a
role, and shows the lock refused without that column grant.
