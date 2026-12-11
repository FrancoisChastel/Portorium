# Signed inspection reports

An inspection ends when its owner signs it. Signing freezes everything the inspection recorded
into one report row, builds a report from it with a pure function, signs the report's hash with
the platform key and records both hashes in the audit log. Like a decision, a report can be checked
years later: the same frozen inputs give the same report, with the same hash, under a valid
signature. A correction after signing is a new revision; signed reports are never changed. The
decision to record outcomes this way is [ADR 0006](adr/0006-outcomes-as-append-only-revisions.md);
the draft that is signed is described in [inspections.md](inspections.md), and what is hashed and
signed, the trusted keys, their rotation and verification in
[report-signatures.md](report-signatures.md).

The implementation is in [`src/portorium/reports/`](../src/portorium/reports/). The kernel is
pure: `frozen.py` (the frozen inputs), `reading.py` and `builder.py` (the report builder),
`results.py` (the result), `model.py` (the report JSON), `render.py` (labels and sentences) and
`signature.py` (the JWS). `signing.py`, `revising.py`, `verification.py`, `reads.py`, `latest.py`,
`api.py`, `views.py` and `orm.py` hold the database and the API.

## Contents

- [Signing](#signing)
- [The result](#the-result)
- [The frozen inputs](#the-frozen-inputs)
- [The report](#the-report)
- [Rendering](#rendering)
- [Signature and verification](#signature-and-verification)
- [Revisions](#revisions)
- [Lists, statistics and the intelligence list](#lists-statistics-and-the-intelligence-list)
- [API](#api)
- [Storage and integrity](#storage-and-integrity)

## Signing

`POST /v1/inspections/{id}/sign` with `{"expected_sequence": n}`. Only the owner signs
(`403 not_owner`), with `outcomes:record`, only an `open` inspection (`409 inspection_not_open`:
resume a paused or pending one first), and only once nothing blocks it: while the draft's
`blockers` are not empty the answer is `409 inspection_blocked`, with the blockers in `details`. A
client that has not seen the last event gets `409 inspection_changed`, as for every write.

Signing writes, in one transaction and in this order:

1. the inspection's last event, `signed`, with the report's id and revision;
2. the report row: the frozen inputs, their hash, the report's hash, the platform's signature and
   key id, and the head of the inspection's chain, which is that `signed` event;
3. the inspection, moved to `signed` with `closed_at`;
4. the audit entry `inspection.signed` (entity `inspection`), with `report_id`, `revision`,
   `report_sha256`, `frozen_inputs_sha256`, `last_sequence`, `last_hash`, `event_sha256` (the
   `signed` event, which is the head) and `key_id`.

The frozen inputs are hashed, and the report built, from the JSON the database stores, read back
before anything is derived from it, as decisions are: PostgreSQL's JSONB does not keep every
number as it came (`-0.0`, `1e+22`). After the insert, the row is read back and its hash checked
again.

The answer is `201` with the report (as `GET /v1/reports/{id}` returns it). A signed inspection
reads as before, with `status: "signed"`, `closed_at` and its `report_id`, and takes no more events.
A declaration is inspected once: opening another inspection of a declaration whose inspection is
signed answers `409 report_exists` with the `report_id` to revise.

## The result

Before signing, the officer may record the result with a draft event, `outcome_declared`:

```json
{"kind": "outcome_declared",
 "outcome": {"result": "inconclusive", "reason": "analysis_inconclusive", "note": "No answer from the laboratory."}}
```

`{"kind": "outcome_declared", "outcome": null}` withdraws it. When none is declared, the result
derives from the accepted findings (`results.derive_result`, pure):

| Result | When |
|---|---|
| `irregularity` | Not declared, and at least one finding's type is an infraction in the taxonomy |
| `compliant` | Not declared, and no finding is an infraction (or there is no finding) |
| `inconclusive` | Declared, with a reason (`insufficient_evidence`, `analysis_inconclusive` or `other`) and a note |
| `not_performed` | Declared, with a reason (`goods_unavailable`, `declaration_cancelled`, `unsafe_conditions` or `other`) and a note |

A reason that is not one of its result's is refused (`422`). Two blockers keep a declared result
honest:

- `not_performed_with_evidence`: an inspection declared not performed carries no evidence of one,
  so a finding, a correction (administrative ones included), a reason answered `confirmed` or
  `not_confirmed`, or a ticked checklist item blocks signing. Reasons are answered `not_checked`.
  The blocker on the control performed still applies: such an inspection records
  `control_performed: "none"` (a control type of the policy) or whatever was in fact done.
- `inconclusive_with_infraction`: a declared `inconclusive` cannot hide an infraction, so a finding
  of an infraction type blocks it; the result is then `irregularity`. An inconclusive result keeps
  its other findings.

Each finding keeps its severity. A finding is **material** when its severity is `medium` or
`high`, whether or not it is an infraction, so material findings can be counted apart. The
report's `result` lists the infraction findings and the material findings by id:

```json
{"code": "irregularity", "declared": false, "reason": null, "note": null,
 "infractions": ["F1"], "material": ["F1"]}
```

## The frozen inputs

The frozen inputs are the inspection's state just after its `signed` event, as stored JSON. They
hold everything the report is built from; the only other inputs are the taxonomy and settings
versions they name, whose hashes they hold. Nothing else is read at verification time.

| Key | Holds |
|---|---|
| `inspection_id`, `revision`, `supersedes` | The inspection, its revision, and for a revision the report it supersedes (`report_id`, `report_sha256`, `reason`) |
| `decision_id`, `controlling_decision_id` | The version it was opened on, and the decision whose instruction it followed |
| `declaration_id`, `declaration_version`, `office` | The declaration and the version inspected |
| `control_type`, `opening` | The control type instructed, and how the inspection was opened |
| `draft` | The folded draft: `corrections`, `findings` (with provenance, decision, locked fields and fields left for the risk office), `proposals` and `dropped`, `suggestions` (every exchange with the text-to-finding plugin, the officer's text included; absent from reports signed before them), `reason_checks`, `checklist`, `details` (control performed, scope, scan, declarant, seals, samples, documents checked, observations, intelligence signal), the declared `outcome`, and the counters `corrections_made` and `findings_made` |
| `documents_checked` | The declaration's documents that were checked, copied from its snapshot, with their position |
| `times` | `opened_at`, `signed_at` (ISO 8601 strings), `active_seconds` (whole seconds, rounded down) and the officer's `notes` about time |
| `versions` | `taxonomy` and `taxonomy_sha256`, `settings` and `settings_sha256` (the hashes of the documents as stored), `policy`, `report_builder` and `renderer` |
| `head` | `last_sequence` and `last_hash`: the `signed` event |
| `signer` | The officer's subject |

An example, abridged (`...` stands for identifiers and hashes):

```json
{
  "inspection_id": "6746...", "revision": 1, "supersedes": null,
  "decision_id": "41c4...", "controlling_decision_id": "41c4...",
  "declaration_id": "D-GOLD-3", "declaration_version": 1, "office": "NBO",
  "control_type": "documentary",
  "opening": {"via": "direct", "reason": "supervisor_instruction", "note": null, "officer_initiated": false},
  "draft": {
    "corrections": [],
    "findings": [{"id": "F1", "type": "QTY.003", "line_no": 2, "fields": {"quantity": "12", "unit": "kg"},
                  "left_for_risk_office": [], "severity": "high", "locked": [],
                  "provenance": {"source": "officer"}, "decision": "added"}],
    "proposals": [], "dropped": [],
    "reason_checks": [{"reason": "rule:R-9D9C9DA409@1", "answer": "confirmed"}],
    "checklist": [{"item": "invoice", "ticked": false}],
    "details": {"control_performed": "documentary", "scope": null, "scan": null, "...": "..."},
    "outcome": {"result": "inconclusive", "reason": "analysis_inconclusive", "note": "No answer."},
    "corrections_made": 0, "findings_made": 1
  },
  "documents_checked": [],
  "times": {"opened_at": "2026-12-08T15:35:31.129094+00:00", "signed_at": "2026-12-08T15:35:31.142669+00:00",
            "active_seconds": 0, "notes": []},
  "versions": {"taxonomy": 1, "taxonomy_sha256": "6106...", "settings": 1, "settings_sha256": "d7eb...",
               "policy": 1, "report_builder": 1, "renderer": 1},
  "head": {"last_sequence": 6, "last_hash": "c7bc..."},
  "signer": "officer-flo"
}
```

## The report

`build_report(frozen_inputs, taxonomy, settings)` is pure, and versioned like the decision index:
the frozen inputs name the builder version they were signed with, `BUILDERS` maps each version to
its builder, and verification builds a report again with the version it names. A later change to
what a report shows adds a version (`REPORT_BUILDER_VERSION`, today 2); an unknown version is a
mismatch (`report.report_builder_version`), never a silent rebuild with another builder. Each
builder reads only the keys it uses, without coercing types (`READERS`), so the inspection's models
can grow without changing a signed report; verification and the intelligence list read the frozen
inputs as the builder they name does.

| Builder | Reports | What it adds |
|---|---|---|
| 1 | Signed before text to finding | Everything below except the text-to-finding contributions |
| 2 | Signed since (0.2, P9) | Each text-to-finding plugin's contribution in `ai_contributions`, and a finding provenance that may hold the candidate's position, a number. A report with no suggestion is builder 1's report with `report_builder_version: 2` |

The report is **code-based JSON**: codes and values, never words. It holds:

| Key | Holds |
|---|---|
| `report_builder_version`, `inspection_id`, `revision`, `supersedes` | Which builder, which inspection, which revision, and what it supersedes |
| `header` | `declaration_id`, `declaration_version` (inspected), `decision_id`, `controlling_decision_id`, `office`, `control_instructed`, `control_performed`, `officer`, `opened_at`, `signed_at`, `active_seconds`, `versions` (the taxonomy and settings versions with their documents' hashes, the policy version and the renderer version) and `official_language` (the settings' `report_language`) |
| `result` | See [The result](#the-result) |
| `findings` | `id`, `type`, `category`, `line_no`, `fields`, `left_for_risk_office`, `severity`, `infraction`, `material`, `provenance`, `decision` |
| `corrections` | `id`, `path`, `line_no`, `declared`, `found`, `justification` (a removed line's), `proposed_types`, `resolution` (`kind`, `finding_id`, `justification`) and `administrative`: administrative corrections are flagged and carry their justification |
| `reason_checks` | The answer to each reason, keyed by reason. No recommendation, as in the officer view |
| `checklist` | Every item of the checklist, ticked or not |
| `details` | `scope`, `scan`, `declarant_present`, `declarant_acknowledged`, `seals_broken`, `seals_applied`, `samples` |
| `documents_checked` | Each with its `position`, `kind`, `number`, `date`, `issuer`, `reference` and `sha256` |
| `observations`, `intelligence` | As the officer wrote them; the signal is `{"category", "note"}` |
| `ai_contributions` | Per signal provider: `plugin_id`, `plugin_version`, `model_version`, what it `proposed`, what was `confirmed` (with the finding), what was `rejected` (with the officer's reason) and what was `dropped` against the taxonomy. A proposal's confidence is not in the report. Then, from builder 2, per text-to-finding plugin (below) |
| `time_notes` | The officer's notes about time |
| `chain` | The head of the inspection's chain, so the signature binds every event |
| `frozen_inputs_sha256` | So the signature binds every frozen input, including those the report does not show |

**Text-to-finding contributions** (builder 2) count, per plugin, what the officer's sentences
produced, in the order the plugin was first asked. The sentences stay in the frozen inputs; the
report holds counts only, and no confidence:

```json
{"plugin_id": "text-to-finding", "capability": "text_to_findings",
 "plugin_versions": ["0.1.0"], "model_versions": ["heuristic-2"],
 "suggestions": 2, "failed": 1, "candidates_offered": 2, "candidates_used": 1,
 "fallback_reasons": {"busy": 1}}
```

| Key | Counts |
|---|---|
| `plugin_versions`, `model_versions` | Each manifest version asked, and each model or heuristic version that answered, in the order first seen |
| `suggestions` | Exchanges recorded, failed calls included |
| `failed` | Exchanges whose call did not succeed (`timeout`, `error`, `invalid_response`) |
| `candidates_offered` | Candidates the findings list accepted, over every suggestion |
| `candidates_used` | Candidates that are findings of the report |
| `fallback_reasons` | How often the plugin's heuristic answered instead of its model, by reason |

`report_sha256` is the SHA-256 of the report's canonical JSON, spelled out exactly in
[report-signatures.md](report-signatures.md#canonical-json). The report holds no floating-point
number. The `inconclusive` example above gives:

```json
{
  "report_builder_version": 1, "inspection_id": "6746...", "revision": 1, "supersedes": null,
  "header": {"declaration_id": "D-GOLD-3", "declaration_version": 1, "decision_id": "41c4...",
             "controlling_decision_id": "41c4...", "office": "NBO", "control_instructed": "documentary",
             "control_performed": "documentary", "officer": "officer-flo",
             "opened_at": "2026-12-08T15:35:31.129094+00:00", "signed_at": "2026-12-08T15:35:31.142669+00:00",
             "active_seconds": 0, "official_language": "en",
             "versions": {"taxonomy": 1, "taxonomy_sha256": "6106...", "settings": 1,
                          "settings_sha256": "d7eb...", "policy": 1, "renderer": 1}},
  "result": {"code": "inconclusive", "declared": true, "reason": "analysis_inconclusive", "note": "No answer.",
             "infractions": ["F1"], "material": ["F1"]},
  "findings": [{"id": "F1", "type": "QTY.003", "category": "QTY", "line_no": 2,
                "fields": {"quantity": "12", "unit": "kg"}, "left_for_risk_office": [], "severity": "high",
                "infraction": true, "material": true, "provenance": {"source": "officer"}, "decision": "added"}],
  "corrections": [],
  "reason_checks": {"rule:R-9D9C9DA409@1": "confirmed"},
  "checklist": [{"item": "invoice", "ticked": false}],
  "details": {"scope": null, "scan": null, "declarant_present": null, "declarant_acknowledged": null,
              "seals_broken": [], "seals_applied": [], "samples": []},
  "documents_checked": [], "observations": null, "intelligence": null,
  "ai_contributions": [], "time_notes": [],
  "chain": {"last_sequence": 6, "last_hash": "c7bc..."},
  "frozen_inputs_sha256": "22db..."
}
```

**Golden fixtures.** [`tests/golden/reports/`](../tests/golden/reports/) holds representative
signed reports (nothing found; an irregularity with every source of finding, an administrative
correction, documents, a signal, AI contributions and officer text outside ASCII; a declared
inconclusive result; an inspection not performed; a revision), with their frozen inputs, report
JSON, hash, signature and renderings (official, and a French courtesy translation), and the
taxonomy, settings and published report keys they were signed under. Those of builder 1 and
renderer 1 are at the root of the folder; each later pair of versions has its own folder, such as
`builder-2-renderer-1/`, whose irregularity also has a finding drafted from a suggestion and a
suggestion whose call failed. `tests/unit/test_golden_reports.py` builds and renders every set
again on every run and requires the same JSON, the same hash, the same renderings and a valid
signature. `tests/golden/capture_reports.py` records them, once per builder or renderer version;
it never overwrites a fixture.

## Rendering

`render(report, taxonomy, settings, language)` is pure and returns localized data, not HTML;
printing to PDF is the console's. It gives:

- each finding's type and category labels, each field's label and, for an `enum` value, its option
  label, and the finding's **sentence**: the type's summary template filled with its values (an
  option label for an enum, the number for `{line_no}`, and an em dash for a value not filled in);
- the names of the control instructed and the control performed, the scope's label, each
  checklist item's label and the intelligence category's label, from the settings.

The report is rendered in the settings' official `report_language` by default; that rendering has
`official: true`. Any other language the settings enable is a **courtesy translation** of the same
JSON, `official: false`; another language is refused (`422`). A settings text missing in a courtesy
language falls back to the report language; a taxonomy text to the report language, then to the
taxonomy's default language. A code without a label is shown as the code. Codes the core defines
(the result, answers, reason codes, correction paths) are left as codes for the console's message
catalogues, and what the officer wrote is never translated. The taxonomy and settings used are the
versions the report names, not today's.

The renderer is versioned like the builder (`RENDERER_VERSION`, today 1, and `RENDERERS`): a
report names the renderer it was signed with, and an unknown one refuses to render. The signed
artefact is the code JSON; the official text is reproducible from it, from the documents whose
hashes it holds and from that renderer version, and verification refuses documents that changed
([report-signatures.md](report-signatures.md#what-is-signed)).

## Signature and verification

The report's hash is signed with the platform key as a compact JWS (`typ`
`vnd.portorium.report+jws`, payload `iss`, `report_id`, `report_sha256`), checkable with
`GET /.well-known/report-keys.json`. The keys a report is checked with are configuration, never a
table: the current key, the retired keys (`PORTORIUM_REPORT_RETIRED_KEYS`) and the ids of lost
keys (`PORTORIUM_REPORT_LOST_KEY_IDS`); any other key id is a mismatch. `POST
/v1/reports/{id}/verify` answers `reproduced`, `mismatch` with differences named `report.*`, or
`key_unavailable` for a clean report whose key was declared lost. The canonical JSON, the JWS, the
trusted keys, the rotation procedure, what a signature proves and every difference are in
[report-signatures.md](report-signatures.md).

## Revisions

A signed report never changes. A correction after signing is `POST /v1/reports/{id}/revise` with
`{"reason": "..."}` (`outcomes:record`; the owner or any other officer, within the report's
office). It opens a **new inspection draft, revision n + 1**, owned by whoever revised:

- its first event, `opened_as_revision`, carries the frozen draft of the report it corrects
  (corrections, findings, proposals, suggestions, reason checks, checklist, details, declared
  outcome and the counters, so identifiers are never reused) and names that report, its hash and the reason;
- it is of the same declaration version, follows the same controlling decision, keeps the opening
  of the first draft and the taxonomy, settings and policy versions the report was signed under,
  so every finding still reads as it did. Its times, active time and notes about time are its own;
- it is audited (`inspection.revision_opened`, with `revision`, `revises`, `report_sha256`,
  `reason` and the event's hash), and reading it checks that, as for an opening.

Signing it produces report revision n + 1, whose `supersedes` names revision n (`report_id`,
`report_sha256` and the reason, in the report itself). Both are kept and both verify. Revisions
are numbered per declaration. Only the latest revision can be revised (`409 report_superseded`,
with the latest `report_id`), and a declaration has one draft at a time (`409 inspection_exists`):
the partial unique index on unsigned inspections allows a revision's draft while earlier revisions
are signed. A report that does not read as signed (its hash, documents or signature) cannot be
revised (`409 report_unreadable`).

**A newer controlled version.** A declaration is inspected once, with one exception: when a version
with a control outcome is decided after the version the last report inspected (an amendment drawn
into the control group, or sent to control by a rule), the declaration waits again, and "start
next" or `POST /v1/decisions/{id}/inspection` opens a new draft of it as the next revision. It is opened like a first draft, on the
latest version, following the controlling decision, with the taxonomy, settings and policy in
force and that version's proposals; its `opening.via` is `newer_controlled_version` (a direct
opening keeps the officer's reason and note), and its `revises` names the last report, with no
reason. Signing it gives a report on the newer version that supersedes the last one. Every other
opening of a signed declaration is `409 report_exists`. Such a declaration is back in the waiting
list, since its newer controlled version, until that draft is opened
([inspections.md](inspections.md#waiting-list-and-start-next)).

## Lists, statistics and the intelligence list

- `GET /v1/reports?declaration_id=...` and `GET /v1/decisions/{id}/reports` (any decision of the
  declaration) list a declaration's revisions, the first first: `id`, `inspection_id`,
  `revision`, `supersedes`, `superseded_by`, `declaration_id`, `declaration_version`, `office`,
  `result`, `signed_at`, `signed_by` and `report_sha256`. A caller whose token names an office
  lists only that office's reports, and another office's decision is not found
  (`404 not_found`).
- **The control group's outcome.** `reports.latest.inspected_versions` is the decision index's
  `InspectedVersions` seam, which the caller passes to `index.control_group` (the index does not
  import reports): for each declaration with a report signed by `as_of`, the version its latest
  revision inspected and its result, one row per declaration. A member of the control group is
  **non-response** when it has no report, when its latest report is `not_performed`, or when that
  report inspected a version earlier than the member's first selected version, which says nothing
  about the version drawn. A report on a declaration that was never drawn (an officer may open a
  declaration with no control outcome) adds no member: the group is drawn from the decisions
  alone.
- **Intelligence.** `GET /v1/intelligence?as_of=...&office=...&limit=...&offset=...` lists the
  signals of each declaration's latest report signed by `as_of` (now by default; a time with its
  zone), oldest signed first: `report_id`, `declaration_id`, `declaration_version`, `office`,
  `signed_at`, `category` and `note`. A signal a revision removed is no longer listed from that
  revision's signing on. It needs `rules:read`, which no officer's account may hold (such an
  account is refused with `403 role_conflict`), and is refused to anyone holding
  `decisions:instruct` in any case, and to the tokens officers delegate. A token that names an
  office sees that office's signals.

## API

| Route | Permission | Does |
|---|---|---|
| `POST /v1/inspections/{id}/sign` | `outcomes:record`, the owner | Sign: `{"expected_sequence"}` (`201`, the report) |
| `POST /v1/reports/{id}/revise` | `outcomes:record` | Open the next revision: `{"reason"}` (`201`, the inspection) |
| `POST /v1/reports/{id}/verify` | `outcomes:read` | Verify the report |
| `GET /v1/reports/{id}?lang=...` | `outcomes:read` | The report, its rendering, `official` and the signature |
| `GET /v1/reports?declaration_id=...` | `outcomes:read` | A declaration's revisions |
| `GET /v1/decisions/{id}/reports` | `outcomes:read` | The same, by any decision of the declaration |
| `GET /v1/intelligence` | `rules:read`, not officers | The intelligence list |
| `GET /.well-known/report-keys.json` | none | The current and retired report-verification keys, with `retired_at` |

A caller whose token names an office reaches only that office's reports (another's is not found).
A delegated token reads reports with the officer who signed withheld (`signed_by` and
`header.officer` are `null`), so it cannot recompute the report's hash; it can ask the core to
verify it. A report holds nothing about the random draw: it is written from the
inspection, which embeds only the officer view of its decision (ADR 0013), and the tests apply the
officer view's denylist to every report response.

Errors: `403 forbidden`, `not_owner` or `outside_office`; `404 not_found`;
`409 inspection_blocked` (with the blockers), `inspection_not_open`, `inspection_changed`,
`inspection_exists`, `report_exists`, `report_superseded` or `report_unreadable` (with the
`report_id`, also from the intelligence list);
`422 invalid_request`.

## Storage and integrity

Migration 0006 adds `inspection_reports`:

| Column | Holds |
|---|---|
| `id` | The report id (UUID) |
| `inspection_id` | The inspection signed; unique |
| `revision`, `supersedes` | The revision, from 1 per declaration (unique with `declaration_id`), and the report it supersedes (a foreign key to this table; `null` exactly for revision 1) |
| `declaration_id`, `declaration_version`, `decision_id`, `controlling_decision_id`, `office` | What was inspected (foreign keys to `decisions`) |
| `result`, `intelligence_category` | For queries; verification checks them against the frozen inputs |
| `signed_by`, `signed_at` | Who signed, and when (the `signed` event's time) |
| `last_sequence`, `last_hash` | The head of the inspection's chain: its `signed` event |
| `frozen_inputs`, `frozen_inputs_sha256` | The frozen inputs (JSONB on PostgreSQL) and their hash |
| `report_builder_version`, `report_sha256` | The builder and the report's hash |
| `key_id`, `signature` | The platform key's id and the compact JWS |

It is indexed on `signed_at`, for the statistics seam and the intelligence list.

On PostgreSQL, triggers refuse:

- any `UPDATE`, `DELETE` or `TRUNCATE` on reports;
- a report written other than as its inspection is signed: its inspection must not be signed yet
  when the report is inserted, and must be signed at the report's head when the transaction
  commits (a deferred constraint trigger);
- a report that does not name its inspection's `signed` event as its head (an event that names
  the report and was written at the report's `signed_at`), is not signed by the inspection's
  owner, is not of what its inspection was opened on, is not its declaration's next revision, or
  does not supersede its declaration's last report;
- an inspection moving to `signed` other than from `open`, without `closed_at`, or without its
  report at the same head.

CHECK constraints hold with the triggers switched off: a revision of at least 1, `supersedes`
exactly when the revision is not the first, a known result, a head of at least two events, a
builder version of at least 1, and `closed_at` on every signed inspection. As for every trigger, a
role that owns the tables can remove them; see `SECURITY.md`.

**Grants.** Besides those of [inspections](inspections.md#storage-and-integrity), the service role
needs `SELECT` and `INSERT` on `inspection_reports`. Revising locks the signed inspection's row
(`SELECT ... FOR NO KEY UPDATE`), which the `UPDATE` grant on `inspections` already allows.
`tests/api/test_inspection_grants.py` signs, revises, reads and verifies as such a role.
