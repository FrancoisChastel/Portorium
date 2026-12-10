# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Before 1.0, a minor version
may contain breaking changes; they are listed under **Changed** or **Removed**.

## [Unreleased]

### Added

- **Finding taxonomy.** A versioned document that defines the findings an inspection can record:
  categories, and finding types with their fields, infraction flag, default severity, conflicts,
  report summary template, search keywords, correction mappings and an optional reference marked as
  verified or not. Every label and template exists in each language the document declares, and the
  document is validated as a whole. See `docs/outcomes.md`.
- **Strict taxonomy rules, since an approved taxonomy can never change:**
  - a type is line-level when it has a `line` field, which must be the one field named `line_no`,
    and only then may its summary use `{line_no}`;
  - a correction on a line must fill `line_no` from `$line_no`, `$line_no` exists only on line
    corrections, an added or removed line gives nothing but its number, numeric values fill only
    `number` or `amount` fields, text values only `string` or `text` fields, and `enum` fields are
    never pre-filled;
  - conflicts are listed on both types and only once, and apply per line between line-level types;
  - type codes take ASCII digits only, language tags may carry a script and a region (`fr-CH`,
    `zh-Hant`, `es-419`, `sr-Latn-RS`), and texts may not contain control or bidirectional
    characters, or line and paragraph separators (U+2028, U+2029), and may not be made only of
    invisible characters such as zero-width spaces, soft hyphens, tag characters or variation
    selectors (the same rules apply to deployment settings);
  - at most 20 problems are reported at a time.
- **Taxonomy lifecycle and API.** `POST /v1/taxonomies`, `GET /v1/taxonomies` (summaries with the
  document's hash and counts), `GET /v1/taxonomies/active`, `GET /v1/taxonomies/{version}`,
  `POST .../approve` and `POST .../reject`. A draft is approved by someone other than its author,
  and approval supersedes the active version. Each write is audited with the SHA-256 of the
  document.
- **Database migration 0002.** The `taxonomy_versions` table. On PostgreSQL, triggers refuse to
  delete taxonomy versions, to change a document even in draft, to move a status other than draft
  to active or rejected and active to superseded, and to rewrite a review.
- **Permissions.** `outcomes:read` (reads the taxonomy) for `verifier`, `rule_author`,
  `rule_approver`, `risk_admin` and `auditor`; `taxonomy:write` and `taxonomy:approve` for
  `risk_admin`. The `integrator` role gets neither.
- **Example taxonomy.** `examples/taxonomy/findings-v1.json`: 10 categories and 69 finding types in
  English and French, with correction mappings, valuation estimates based on the methods of the WTO
  Valuation Agreement, and references that are marked to verify.
- **Deployment settings.** A versioned document that never changes a decision: the languages
  enabled and the default, the official language in which reports are signed and printed, a
  localized name and instruction for each channel and control type, and for each control type the
  inspection sections it shows (documents, scanner result, physical examination with its scopes,
  declarant presence, seals, samples) and a standard checklist, required whenever the control type
  shows a section. Every text must be in the default and the report language and only in enabled
  languages; control and bidirectional characters are refused. Codes are not checked against the
  policy. See `docs/settings.md`.
- **Settings lifecycle and API.** `POST /v1/settings`, `GET /v1/settings` (summaries with the
  document's hash and languages), `GET /v1/settings/active` (with the document's hash, the active
  policy's version and `warnings` for channels and control types the policy and the settings do
  not share; with no active policy, control types labelled but not configured or the reverse),
  `GET /v1/settings/{version}`, `POST .../approve` and `POST .../reject`. A draft is
  approved by an administrator other than its author, and approval supersedes the active version.
  Each write is audited with the SHA-256 of the document.
- **Database migration 0003.** The `settings_versions` table, with the same PostgreSQL triggers as
  taxonomy versions: no delete or truncate, no change to a document even in draft, status only from
  draft to active or rejected and from active to superseded, and a review written once. For both
  settings and taxonomy versions, a trigger refuses inserting anything but a draft without a
  review, and CHECK constraints require a known status, a reviewer and review time out of draft,
  and a reviewer other than the author once approved.
- **Settings permissions.** `settings:read` for `verifier`, `rule_author`, `rule_approver`,
  `risk_admin` and `auditor`; `settings:manage` and `settings:approve` for `risk_admin`. The
  `integrator` role gets none of them.
- **Example settings.** `examples/settings/settings-v1.json`: labels and instructions in English
  and French for the example policy's channels and control types, the sections of each control
  type, and standard checklists for documentary, scanner and physical controls.
- **Officer view of decisions, and the permission `decisions:instruct`.** Officers are told what to
  check and why, but not which declarations are random checks (ADR 0013). The view holds the
  outcome, the `reasons` (each rule hit the policy defines, with its title and triggers, then each
  signal that met a threshold, with its service and score) and `services_unavailable` (plugins
  whose call failed). It never holds the baseline, the basis, the random draw, the seed, the
  evaluated rules, the declaration snapshot, or a reason's recommendation, mandatory flag or
  threshold. A signal that met several thresholds is one reason. The reasons are computed from the
  stored result and its policy version, so the view works for every stored decision. See
  `docs/architecture.md` ("Who sees what") and `docs/plugins.md`.
- **Documents attached to a declaration.** The canonical declaration gains an optional `documents`
  list, at most 200 distinct entries in the order they were lodged: a `kind` (`invoice`,
  `packing_list`, `transport_document`, `certificate_of_origin`, `licence` or `other`), a `number`,
  and an optional `date`, `issuer`, `reference` URI and `sha256`. `number` and `issuer` refuse
  control, zero-width, bidirectional formatting and line separator characters, and blank values.
  A reference must be a stable identifier: it may not contain a user name or password, a query
  string or a fragment, and its normalised form is at most 2048 characters. Snapshots stored by 0.1
  read as an empty list, so they still replay and resubmitting them is not a conflict. The core
  stores no files and never fetches a reference; files, photos and documentary control are planned
  for 0.3. See `docs/architecture.md`.
- **Setting `PORTORIUM_DOCUMENT_REFERENCE_SCHEMES`.** The URI schemes a document reference may
  use, comma-separated and lowercase, `https,urn` by default. `POST /v1/decisions` refuses another
  scheme with 422 `invalid_request` and the path of the reference. It is checked only when a
  declaration version is decided for the first time, so a resubmission still returns the stored
  decision after the setting is narrowed.
- **Decision index.** Every decision now writes, in the transaction that stores it, narrow
  append-only rows that statistics can query: a fact row (declaration and version, `decided_at`,
  policy version, rule set, the draw's segment, rate and selection, baseline and final channel and
  control type, basis layer, `index_version`), one row per rule hit, and one row per score
  received, signal expected but not received, or plugin call that gave neither, with the call's
  status and whether the score meets any of the policy's thresholds on that signal. Sets of rule
  versions evaluated together are stored once in `rule_sets`. Foreign keys tie every row to its
  decision. If writing the index fails, the decision is not stored. See "The decision index" in
  `docs/architecture.md`.
- **Database migration 0004.** The tables `rule_sets`, `decision_facts`, `decision_rule_hits` and
  `decision_signal_scores`. On PostgreSQL, triggers refuse `UPDATE`, `DELETE` and `TRUNCATE` on
  all four. **The upgrade indexes every decision already stored**, in batches of 1,000, then
  builds the secondary indexes. On a shared development machine with PostgreSQL 17 on the same
  host it indexed 50,000 decisions in 6 to 7 seconds and 200,000 in 30 seconds, about 6,500 to
  8,500 decisions a second: plan for two to three minutes per million decisions. Before
  upgrading:
  - **stop every instance of the previous version, and run none after the upgrade**: a decision
    that an older instance writes gets no index rows, and verification reports it as a mismatch;
  - the migration runs in **one transaction**; a stored decision that cannot be read stops it,
    with a message naming the decision, and nothing is changed;
  - grant the service's database role `SELECT` and `INSERT` on the four new tables.
- **`portorium index backfill`.** Indexes every stored decision that has no index rows, oldest
  first, and prints how many it indexed. It repairs decisions written by an older instance during
  or after the upgrade, and is safe to run again.
- **Control-group unit.** A declaration is in the control group as of `as_of` if any of its
  versions decided by then was selected. It counts once, at its first selected version, whose
  segment and rate give its weight; its outcome is its latest inspection at any version, and a
  member without one is non-response.
- **Amendments after a control channel.** A query lists the declarations with a version decided
  after an earlier version received a control channel, with both versions' channels, segments
  and selection, for analysts.
- **Inspection drafts.** An officer opens an inspection of a declaration and records what it
  found. The draft is the fold of an append-only, hash-chained log of events belonging to the
  inspection, by a pure reducer; reading an inspection verifies the chain, checks that it ends at
  the inspection's head and that its opening and take-overs are those the audit log recorded, and
  folds it again. A declaration has at most one inspection being drafted. Opening records the
  finding taxonomy, settings and policy in force, how it was opened, the reasons of the officer
  view to check, the checklist of the control type and the findings signal providers proposed. See
  `docs/inspections.md`.
- **An inspection is of a declaration.** It is opened on the latest decided version, whose snapshot
  corrections are read against, and follows the strictest control outcome among the versions so
  far (highest channel rank, ties to the latest), whose instruction, reasons and checklist guide
  it: amending never lowers the control. A version decided while it is open is reported as
  `newer_version_decided`, without blocking signing.
- **What a draft records.** Corrections to the declaration, ranked into candidate finding types by
  the taxonomy's correction mappings (`candidates_for_correction`), then confirmed, replaced by
  another type, or recorded as administrative with a justification of at least ten characters;
  one live correction per path and line (409 `correction_exists`); adding a line proposes
  undeclared goods and removing one needs a justification. Automatic findings, confirmed into a
  pre-filled finding or rejected with a reason, either of which can be undone. Numbers and amounts
  are bounded (20 digits, 4 decimals) before use and stored without exponent or trailing zero. Findings with their
  type, field values checked against the type, line, severity, fields left for the risk office,
  provenance (`correction`, `automatic`, `text_to_finding`, `officer`) and the officer's decision,
  added in bulk. Reason checks, never pre-answered. Checklist ticks. The control performed and its
  scope, the scan result, the declarant's presence and acknowledgement, seals, samples, documents
  checked, observations and an intelligence signal in one of the settings' categories.
- **Server checks.** `problems` and `blockers`, pure: conflicting finding types, required fields
  missing unless left for the risk office, lines that do not exist, unresolved corrections,
  undecided automatic findings, unanswered reasons, no control performed, a scope that does not fit
  it, and, not blocking, unticked checklist items and a newer version decided.
- **Ownership, time and status.** Only the owner writes; another officer takes over with a
  written reason. Pausing, resuming and `pending_external` (a laboratory analysis, an origin
  verification, a valuation query or another reason with a note, and an expected date) are
  server-timed events, and a pure function computes active time from them. Every write carries
  `expected_sequence` and is refused with 409 `inspection_changed` and the current sequence when
  the inspection moved on. Only opening and taking over are audited; drafting never takes the audit
  log's lock.
- **Inspection API.** `POST /v1/inspections/next` ("start next": the oldest waiting declaration,
  never the same one for two officers, under `FOR NO KEY UPDATE SKIP LOCKED`),
  `POST /v1/decisions/{id}/inspection` (a declaration chosen by the officer, which needs a reason:
  `declarant_present`, `urgent_cargo`, `supervisor_instruction` or `other` with a note; the audit
  entry of the opening records `via` and the reason), `GET /v1/inspections` (`status=waiting`: one
  item per declaration with a control outcome and no inspection, oldest first since its first
  controlled version, without reasons; or the inspections in a status), `GET /v1/inspections/{id}`,
  `GET` and `POST /v1/inspections/{id}/events`, and `…/take-over`, `…/pause`, `…/resume`,
  `…/pending`. An inspection embeds the officer view of its controlling decision, never the full
  one.
- **Permission `outcomes:record`,** for `verifier` only and never in a delegated token: it opens,
  takes over and writes inspections. `outcomes:read` now also reads inspections; a delegated token
  reads them with the owner and actors withheld.
- **Office claim.** Tokens may carry an office (`PORTORIUM_OIDC_OFFICE_CLAIM`, `office` by default;
  `portorium dev-token --office`). An officer whose token names one opens inspections only of
  declarations lodged there, does not find an inspection of another office, and lists and "start
  next" are limited to it. A
  token without the claim has no office restriction; one whose claim is not an office code is
  refused. Delegated tokens carry their user's office.
- **Proposed findings in the signal contract.** A signal provider may add an optional
  `proposed_findings` list to its answer (type, pre-filled values, line, confidence, rationale),
  additive within contract version 1. They are stored in the plugin-call record, outside the
  decision result, so replay is unaffected and `plugin_calls_sha256` covers them; a call without
  proposals is stored exactly as before. A malformed proposal is dropped, with a count and a reason
  on the call record; the answer and its signals are kept. Pre-filled numbers stay within
  plus or minus 10^15. See `docs/plugins.md`.
- **Intelligence categories in the deployment settings.** An optional `intelligence_categories`
  list, an id and a localized label each; an inspection's intelligence signal is about one of them.
  The example settings have five, in English and French.
- **Database migration 0005.** The tables `inspections` and `inspection_events`. On PostgreSQL,
  triggers create an inspection open with no event, freeze what it was opened on, let it change
  only by appending an event (its head moves forward to the last event stored), refuse any change
  to a signed inspection, keep events chained, and refuse updating, deleting or truncating either
  table; CHECK constraints hold with the triggers switched off. Partial indexes on `decisions`
  serve the waiting list (one on the declaration's office on PostgreSQL). Grant the service's
  database role `SELECT`, `INSERT` and `UPDATE` on `inspections`, `SELECT` and `INSERT` on
  `inspection_events`, and `UPDATE (id)` on `decisions`, which opening an inspection needs to lock
  a decision row; `docs/inspections.md` lists every grant inspections need.
- **Signed reports.** `POST /v1/inspections/{id}/sign` (the owner, `outcomes:record`, an open
  inspection with no blocker, else `409 inspection_blocked` with the blockers) appends the
  inspection's last event, `signed`, writes one report row holding the **frozen inputs** (the
  folded draft, the documents checked, the times, the versions of the taxonomy, settings, policy
  and report builder, the chain's head and the signer), moves the inspection to `signed` with
  `closed_at`, and audits `inspection.signed` with the report's hash, the frozen inputs' hash and
  the chain's head, in one transaction. The frozen inputs are hashed as the database stores them,
  and hold the hashes of the taxonomy and settings documents and the renderer version, so the
  official wording is under the signature. See `docs/reports.md`.
- **The result.** A new draft event, `outcome_declared`, records `inconclusive` or
  `not_performed` with a reason code and a note (`null` withdraws it). Otherwise the result is
  `irregularity` when an accepted finding's type is an infraction, `compliant` otherwise. An
  inspection declared not performed carries no evidence: a finding, a correction, a reason
  answered `confirmed` or `not_confirmed`, or a ticked item blocks signing
  (`not_performed_with_evidence`). A declared `inconclusive` cannot hide an infraction
  (`inconclusive_with_infraction`). Each finding keeps its severity; medium and high are
  **material**.
- **The report** is code-based JSON built by a pure, versioned `build_report` (builder version 1,
  `BUILDERS`): header, result, findings, corrections (administrative ones flagged and justified),
  reason checks keyed by reason, checklist, details, documents checked, observations, intelligence
  signal, AI contributions per plugin, time notes, the chain's head and the frozen inputs' hash.
  `render`, versioned too (`RENDERER_VERSION`, `RENDERERS`), gives its labels and sentences from
  the taxonomy's summary templates and the settings' labels, in the official `report_language` or
  as a courtesy translation (`official: false`).
- **The signature.** The report's hash is signed with the platform RS256 key, the same key and key
  id as plugin tokens, as a compact JWS (`typ: vnd.portorium.report+jws`, payload `iss`,
  `report_id` and `report_sha256`) that anyone can check with `GET /.well-known/report-keys.json`.
  The canonical JSON is spelled out in `docs/report-signatures.md`.
- **Report keys are configuration.** `PORTORIUM_REPORT_RETIRED_KEYS` (a JWKS document, inline or a
  file, each key with `retired_at` and its RFC 7638 thumbprint as `kid`, checked at startup) and
  `PORTORIUM_REPORT_LOST_KEY_IDS`. `GET /.well-known/report-keys.json` publishes the current and
  retired keys, never in the token JWKS. The rotation procedure is in
  `docs/report-signatures.md`.
- **Verification.** `POST /v1/reports/{id}/verify` builds the report again from its frozen inputs
  and checks both hashes, the columns, the signature, the audit entry and its links, the
  inspection's chain and head, and the taxonomy and settings documents against the hashes the
  report froze. It answers `reproduced`, `mismatch` with stable difference names (`report.*`; a
  key id the configuration does not know is `report.signature`, `unknown_key`), or
  `key_unavailable` only for a clean report whose key was declared lost. Reading a report checks
  its hashes, documents and signature too. Golden report fixtures (`tests/golden/reports/`),
  with their official and French renderings, are built and rendered again on every run.
- **Revisions.** `POST /v1/reports/{id}/revise` (any officer, within the office) opens a new
  draft, revision n + 1, whose first event `opened_as_revision` carries the last report's frozen
  draft, id and hash; signing it gives a report that `supersedes` the last. Both are kept. Opening
  a revision is audited (`inspection.revision_opened`).
- **Report reads.** `GET /v1/reports/{id}?lang=...` (the report, its rendering, `official` and the
  signature), `GET /v1/reports?declaration_id=...` and `GET /v1/decisions/{id}/reports`, with
  `outcomes:read`, within the caller's office; a delegated token reads them without the officer
  who signed.
- **The intelligence list.** `GET /v1/intelligence?as_of=...` lists the intelligence signals of
  each declaration's latest report, with its declaration, office and signing time. It needs
  `rules:read` and is never shown to officers (`decisions:instruct`).
- **The control group's outcome from signed reports.** The decision index's `InspectedVersions`
  seam, now a parameter of `control_group`, is given by signed reports: for each declaration, the
  version its latest report revision signed by `as_of` inspected, and its result. A member whose
  latest report is `not_performed`, or inspected a version earlier than its first selected
  version, is non-response. A report on a declaration that was never drawn adds no member.
- **Database migration 0006.** The table `inspection_reports`. On PostgreSQL, triggers refuse any
  change to a report, a report not written as its inspection is signed (a deferred constraint
  trigger checks the inspection is signed at the report's head when the transaction commits), one
  that does not name the inspection's `signed` event (which must name the report and carry its
  signing time), is not signed by the inspection's owner or is not its declaration's next
  revision, and an inspection moving to `signed` other than from open, without `closed_at` or
  without its report. CHECK constraints hold with the triggers switched off. Grant the service's database role
  `SELECT` and `INSERT` on `inspection_reports`.
- **Database migration 0007: policy and rule versions go through review.** Until now a statement
  run as the service's role could insert an active policy or rule version, approve one as its own
  author, move a published policy back to draft (0001 already refused this for rules) or rewrite a
  review. On PostgreSQL, triggers now refuse inserting a policy version other than as a draft
  without a review, or a rule version other than as a draft without a submission or a review; any
  status move the services do not make (for a policy, draft to active or rejected and active to
  superseded; for a rule, draft to in review, in review to active or rejected, active to paused
  and back, and active or paused to superseded or retired); and writing a submission or a review
  other than once, in the move that records it. CHECK constraints hold with the triggers switched
  off: a known status, the submission and the review present, under a name that is not empty,
  exactly when the status says they were recorded, and an approved version reviewed by someone
  other than its author (and, for a rule, its submitter). An author may still reject their own
  version. A review time is not compared with the creation time, since the clocks that wrote
  existing rows may disagree. 0001's triggers are unchanged.
  **Upgrade note: run 0007 with the service stopped, as for 0004. It checks the policy and rule
  versions already stored, and can stop.**
  - **Stop every instance first.** 0007 locks `policy_versions` and `rule_versions` until the
    upgrade commits, which blocks every decision. It waits at most 10 seconds for these locks; if
    another transaction holds them longer, or a deadlock with one is detected, the upgrade stops
    and says so. Stop the service, or retry when nothing else is using these tables.
  - **The constraints are added `NOT VALID`, every stored row is checked, and only then are they
    validated.** A database whose versions were all written through the API passes. If a row
    breaks a constraint, the upgrade stops with a message naming the table, the rule broken and
    each row (`version 3`, `R-0AE1C520BD version 1`; at most 50 per rule, then how many more).
  - **A stop changes nothing.** The upgrade runs in one transaction, so the database stays at the
    revision it had, and the previous version can keep running. `portorium db upgrade` prints the
    message, without a traceback, and exits with status 1.

  The services never write such a row, so each one named was written outside them. For each:
  - **Find out how it was written.** Its audit entries
    (`GET /v1/audit?entity_type=policy&entity_id=<version>`, or `entity_type=rule` and the rule's
    id) show whether it was created, submitted and reviewed through the API, and by whom. The
    decisions taken under it can still be checked: `POST /v1/decisions/{id}/verify` reports a
    version with no audit entry for its content as a `policy` or `rule:<id>@<version>` difference.
  - **If the version should never have been in force, stop there.** Investigate the decisions
    taken under it with whoever answers for the deployment's controls before changing anything.
  - **If it should stand, a second administrator reviews it now.** That is someone other than its
    author (and, for a rule, its submitter), who reads the version through the API and approves
    it. A database owner then records that real review on the row: the reviewer's subject, the
    time of this review (not the original time), and a comment saying it was a retroactive review
    after the 0007 check. A rule version with no submission gets the submission of whoever puts it
    forward for this review, at this time. Before 0007 is applied nothing refuses this update, and
    it is the only change to make.
  - **Record the intervention outside the database**, in the operator's change log: the audit log
    cannot be written by hand.
  - **No step may invent a review or a submission that did not happen.** Other rows named (an
    unknown status, a draft carrying a review, an empty name) were also written outside the
    services: investigate them the same way, and record whatever is done.
  - Run `portorium db upgrade` again.
- **Plugin capabilities.** A manifest may list `capabilities`, services the core calls with a
  service token; `text_to_findings` is the only one, and only an `assistant` may declare it. A
  manifest without capabilities is stored and hashed as before, and the audit entries of a
  registration or a replacement list the capabilities. This is an additive change within plugin
  contract version 1. The text-to-finding plugin's manifest is
  `examples/manifests/text-to-finding.json`.
- **Text to finding.** `POST /v1/inspections/{id}/suggest` with `{expected_sequence, text,
  locale}` (the owner of an open inspection, `outcomes:record`, within the office). The core calls
  the one enabled text-to-finding plugin at `POST {base_url}/v1/findings/suggest` with a service
  token, sending the officer's text and locale, the whole findings list the inspection was opened
  with and its `document_sha256`, the snapshot's lines and the first 100 officer-view reasons, as
  UTF-8 JSON within the plugin's 2 MiB cap (only the first 20 lines when the whole declaration
  would not fit; else nothing is sent and the suggestion is recorded as `request_too_large`); with
  no such plugin it answers `409 text_to_finding_unavailable`, with several `409
  text_to_finding_ambiguous`, and calls none. Each candidate is checked against that findings
  list; unknown types, malformed candidates, pre-fills for undeclared fields or with invalid
  values, lines the declaration does not have, and matched terms that are not plain text or come
  after the twentieth are dropped and noted. A fallback reason the contract does not list is kept
  as `other`, with the plugin's value. The exchange is recorded as one inspection event,
  `suggestion_recorded` (`S1`, `S2`…, with the plugin and model versions, the source, the fallback
  reason, the call's status and duration, the candidates kept and what was dropped), a failed call
  too, and the answer is `200` with the new sequence and the suggestion. No database connection
  or lock is held while the plugin answers, so a client must hold its own writes meanwhile. See
  `docs/plugins.md` and `docs/inspections.md`.
- **Setting `PORTORIUM_SUGGEST_PER_MINUTE`** (20 by default): how many suggestions an officer may
  ask for in any minute, counted in each process; the next is `429 too_many_suggestions` with a
  `Retry-After` header.
- **Findings drafted from a suggestion.** `findings_added` may name a candidate
  (`"suggestion": {"suggestion_id", "candidate"}`): the finding takes its type, line and pre-fills,
  locked, with provenance `text_to_finding`. The reducer refuses a candidate the inspection does
  not hold, another type, and a candidate that is already a finding. Suggestions are frozen with a
  signed report and carried into its revisions.
- **Report builder 2.** Reports now count, per text-to-finding plugin, the suggestions made, how
  many failed, the candidates offered and used, the plugin and model versions and the fallback
  reasons, in `ai_contributions`; a finding's provenance may hold the candidate's position.
  Builder 1 still builds every report signed with it, unchanged, and verification reads frozen
  inputs as the builder they name does. Golden reports for builder 2 are in
  `tests/golden/reports/builder-2-renderer-1/`.
- **Rule and control-group statistics.** For every rule version and signal threshold, as of a
  time: selectivity, precision, base rate, lift and recall, within each control type performed,
  for every irregularity and for material irregularities (an infraction of medium or high
  severity), with the census and control-group response rates and each cell's inconclusive share.
  Lift is hybrid by default (the census of what a rule flagged over the control group's rate) and
  control-group-only for a rule of the default channel. Each figure carries its interval
  (Wilson's, on Kish's effective sample size when weighted; Miettinen and Nurminen's for a lift,
  defined at zero events, and for the control-group lift mapped over the share flagged as well),
  its counts and response rate. It is withheld as `not_enough_inspections`, with what is missing,
  below a minimum of inspections per cell and of irregularities per cell of random checks, and as
  `no_random_reference` outside the policy's random control type, where random checks are not a
  random sample, or where a rule's flags are sent past the random control type. A rule version or
  threshold is measured only on the random checks it could have flagged, with their response
  counted over them. `inconclusive` reports are non-response. Random checks are weighted by the inverse
  sampling rate times the inverse response rate of their segment. Computed from the decision
  index and the report rows; nothing is aggregated in advance. See `docs/statistics.md`.
- **Statistics API,** for analysts only: `GET /v1/performance/rules`,
  `GET /v1/rules/{id}/versions/{v}/performance`, `GET /v1/performance/thresholds`,
  `GET /v1/performance/control-group` (per segment and overall, with an alert below the
  minimum), `GET /v1/performance/control-group/power`, `GET /v1/performance/random-quality?month=`
  (random checks, drawn with a baseline that was not a control, against targeted inspections,
  within each control type, for one calendar month that has ended; every figure's cell, office or
  network, control type, kind and the reports carrying the measure, needs five officers, and cells
  are withheld together so that no smaller group can be worked out by subtraction:
  `too_few_officers`; never per officer) and `GET /v1/performance/amendments`. Each needs `rules:read` and
  is refused to anyone holding `decisions:instruct`. Every response states its `as_of`, its
  confidence level and the settings used. Reports built by a builder other than 1 or 2 are
  refused with `409 report_unreadable`; the frozen-input paths statistics read are in
  `reports/paths.py`.
- **Settings** `PORTORIUM_STATISTICS_WEIGHTING` (`inverse_rate` or `unweighted`),
  `PORTORIUM_STATISTICS_CONFIDENCE` (0.80 to 0.99, 0.95 by default),
  `PORTORIUM_STATISTICS_MIN_IRREGULARITIES` (5 to 1,000, 10 by default) and
  `PORTORIUM_STATISTICS_MIN_INSPECTIONS` (20 to 100,000 and at least the irregularities, 30 by
  default). No request parameter overrides them.
- **Development dependency** `statsmodels` (with SciPy), used only by the tests that cross-check
  the intervals; the statistics themselves are pure Python. `tests/perf/benchmark_statistics.py`
  times the statistics on synthetic decisions, on demand.
- **A control, once ordered, stands (ADR 0015).** An amendment never lowers an outcome. After the
  engine decides a version on its own content, its channel and its control type are each raised,
  separately, to at least the **standing**: the strictest channel and the strictest control type
  given to any lower version of the declaration, in the current policy's order. A part at its own
  policy's default gives nothing; a code the current policy does not define gives its strictest,
  with a warning. The draw is unchanged (`selected` still means the draw is below the version's
  own rate), and so are the baseline and the basis. The result gains `standing` (`since_version`,
  `channel`, `control_type`, `warnings`) and `unheld`, the outcome before the standing, only when
  there is a standing; a result without one is stored exactly as in 0.1.
  `POST /v1/decisions/{id}/verify` derives the standing again from the lower versions for every
  decision recorded by engine `0.2.0.dev0` or later (by PEP 440, with the new runtime dependency
  `packaging`) and for any result that has one, a missing standing counting as none, and reports
  differences as `standing.since_version`, `standing.channel`, `standing.control_type`,
  `standing.warnings` or `standing.inputs`; replay holds the engine's result at the stored
  standing, and a stored standing in codes its policy does not define is unreadable input. Every
  decision stored by 0.1 verifies as before. See `docs/decision-policy.md`.
- **The officer view's reason of kind `standing`**, `{"kind": "standing", "since_version": N}`,
  last, whenever a version is held at a standing, whether or not it raised the outcome, and never
  with what it holds (ADR 0013).
- **Index version 2 and database migration 0008.** `decision_facts` gains a nullable
  `standing_since_version`; facts derived at index version 2 record it, those written before
  (version 1, including 0004's backfill) keep verifying as they are. `decisions` gains a nullable
  `unheld_control_type`, the control type before the standing, which the waiting list reads
  instead of the result (with the same plans and times as before at 100,000 declarations,
  `tests/perf/benchmark_waiting_list.py`); verification reports one that does not repeat the
  result as an `unheld_control_type` difference, without needing the seed. Nothing is
  backfilled. On PostgreSQL the migration waits at most 10 seconds for both tables and otherwise
  stops, changing nothing (`DecisionTablesBusy`). **Upgrade note: run 0008 with the service
  stopped, as for 0004 and 0007.** Rolling it back after decisions were indexed at version 2
  leaves facts the earlier release reports as index mismatches.
- **Web console, first slice** (`console/`, ADR 0010). React 19, TypeScript and Vite, with a client
  generated from the API's OpenAPI description, English and French message catalogues, and
  self-hosted IBM Plex fonts. Screens: development sign-in; the findings list in force, by
  category, with an accent-insensitive search and the detail of each finding type; the versions of
  the findings list, the upload of a new version, and the review of a draft with what changed since
  the version in force. Navigation follows the person's roles; the API still checks every request.
- **Development sign-in route.** `POST /v1/dev/sign-in` signs a development token for a subject and
  known roles, without a password. It exists only with an explicit `PORTORIUM_DEV_SIGN_IN=true`
  in development with `PORTORIUM_AUTH_MODE=dev`; the service logs a warning at startup when it is
  on, and production refuses the setting. Like `portorium dev-token`, it refuses roles that may
  not be held together with the API's own `403 role_conflict` (ADR 0014), so it never hands out a
  token that every route would refuse.
- **`GET /v1/console/config`**, public and read-only: whether development sign-in is offered.
- **The API serves the built console** under `/console/` when `PORTORIUM_CONSOLE_DIR` names the
  build, with a strict content security policy, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer` and `Permissions-Policy`. Unknown pages fall back to `index.html`.
  The Docker image builds and serves the console.
- **Each taxonomy version carries its fingerprint.** `GET /v1/taxonomies/{version}`, `/active` and
  the write routes return `document_sha256`.
- **`make dev` and `make dev-reset`.** A local runner without Docker: generated secrets, signing key
  and SQLite database in `.dev/`, migrations, a seeded findings list with a draft to review, the
  API on port 18080 and the console's development server on port 5174
  (`PORTORIUM_DEV_API_PORT` and `PORTORIUM_DEV_CONSOLE_PORT` move them).
- **Development data for the screens to come.** `scripts/seed_dev.py` also works through the API,
  in its own process, as seven fictional people with one role each and a connector: the example
  settings, a policy, two rules in force and one in review, a stand-in signal provider that
  proposes findings (disabled once the seed is done), and 42 decisions: a census of 31 footwear
  declarations inspected and signed, enough to show the footwear rule's precision; inspections
  open (with a correction, findings, an undecided proposal and reason checks), paused and pending;
  declarations waiting, one of them held by a standing and one with its documents; and green ones.
  Every write is an API request, so it is audited and verifies. See `console/README.md`.
- **CI** lints, type-checks, tests and builds the console, checks its bundle budget, fails when its
  generated client is stale, and runs the Playwright journeys, axe and the CSP check against the
  build served by the API.
- **Reading a declaration whole.** `GET /v1/declarations/{declaration_id}` (`decisions:read`): the
  latest snapshot; every version, newest first, with its decision in the caller's view (`view`:
  `officer`, `full` or `summary`, as on every decision route); `instruction`, what an inspection
  of it follows, as an inspection shows it, for callers who may see reasons; and `inspection`,
  where its inspection stands (`none`, `waiting`, `open`, `paused`, `pending_external`, `signed`)
  with the draft and the latest report, for callers with `outcomes:read`. A token that names an
  office reads only that office's declarations. Identifiers may hold `/`. See
  `docs/architecture.md`, "Reading declarations".
- **Searching declarations.** `GET /v1/declarations?q=` finds declarations by the start of their
  identifier, in any case, one each with its latest version, the outcome an inspection follows and
  where its inspection stands, paged. No reasons and no count of them (ADR 0013). `office` narrows
  to one office (an officer's own, when the token names one); `importer` needs the full view of
  decisions, so an officer does not list a trader's declarations.
- **Each reason says the version it came from.** In a declaration's `instruction` and an
  inspection's `decision`, every reason carries `from_version`, the version whose decision first
  gave it, so a reason from version 1 is not read against version 2's values, and `key`, what
  its check is recorded under. An inspection's `decision` also carries `channel_rank`, and a
  declaration's `inspection` the `declaration_version` its draft or latest report is about. Only
  read responses carry them: stored events, reports' frozen inputs and plugin requests are
  unchanged.
- **An officer's own inspections.** `GET /v1/inspections?status=open&mine=true` (and `paused`,
  `pending_external`) lists only the caller's own inspections being drafted.
- **Channel ranks.** Declarations and the waiting list's items carry `channel_rank`
  (`{"rank", "highest"}`): the channel's place in the policy it was decided under, from which the
  console colours it. It depends on the channel and the policy only.
- **Database migration 0009.** On PostgreSQL, an index on `lower(declaration_id)` with
  `text_pattern_ops`, which serves the search under any collation, and a partial index on the
  office of held versions, which finds a declaration amended to another office where it now is. Building it holds writes to
  `decisions`; the migration waits at most 10 seconds for the table and otherwise stops, changing
  nothing (`DecisionsBusy`). **Upgrade note: run 0009 with the service stopped, as for 0008.**

### Changed

- **Decisions are office-scoped.** A token that names an office reads, lists and verifies only
  the decisions of declarations at that office (`GET /v1/decisions/{id}`,
  `GET /v1/decisions?declaration_id=`, `POST /v1/decisions/{id}/verify`,
  `GET /v1/decisions/{id}/reports`): another office's decision is `404 not_found`, and the list
  of another office's declaration is empty. Before, an officer at one office read another
  office's outcomes and reasons there.
- **A declaration is at the office of its latest version, on every route.** The waiting list,
  "start next" and direct opening now follow the rule that reading and searching declarations
  follow: an amendment that names another office moves the declaration there, where it waits in
  its turn. Before, it stayed in its first office's list, where "start next" was refused with
  `403 outside_office` on every call while it was the oldest. An inspection already being
  drafted stays with its owner, at the office it was opened at. "Start next" also passes over a
  declaration whose stored snapshot no longer reads, logging it, instead of failing on it.

- **Upgrade note: versions of a declaration are decided in order.** `POST /v1/decisions` refuses
  a version lower than the highest one already decided with `409 version_out_of_order`, whose
  `details.highest_version` names it, before any plugin is called. The refusal is terminal: that
  version can never be decided, so a connector drops it rather than retrying, and sends each
  amendment with a version higher than the last one decided. A version already decided is still
  answered from what was stored, whatever came after it, including a retry that arrives while
  later versions are being decided; the same version with other content is still
  `409 declaration_conflict`, as before. Decisions are taken one at a time under the audit
  chain's lock, which they now take before reading the declaration's lower versions.
- **Upgrade note: the engine version is `0.2.0.dev0`.** The package version, which every decision
  records as `engine_version`, moves from 0.1.0 before any decision with a standing is stored, so
  that no decision held at a standing claims an engine that never held one. `0.2.0.dev0` is a
  PEP 440 development release: it sorts before 0.2.0, and the golden snapshot of the release is
  captured at 0.2.0. Decisions stored by 0.1.0 verify unchanged. Verification derives the
  standing of every decision recorded by `0.2.0.dev0` or later, but not of those recorded by 0.1,
  which never held: **stop every 0.1 instance before upgrading,** since an amendment one of them
  decides afterwards could lower an outcome unreported.
- **An inspection follows the latest version when a standing holds it,** since that version
  carries every lower version's control, and shows the reasons of every version up to the one it
  is opened on, each once; the standing is shown but is not a reason to check. Inspections of
  versions decided before 0.2 follow the strictest version, as before. After a report, a version
  held at the control already reported does not bring the declaration back to the waiting list,
  and opening it is `409 report_exists`: only a version whose own outcome, before the standing,
  is a control waits again. The text-to-finding request's `context.reasons` carries those rule
  and signal reasons, never a standing.
- **The random-check monitor classifies a first report by every version up to the one inspected**
  (targeted when one's baseline was a control, random when one was selected and none's was), not
  by the decision the inspection follows, which a standing may hold. A declaration with one
  version is classified as before. Nothing is stored about the kind, so the rule applies to every
  report the monitor reads, including those signed before the upgrade: a report on a
  declaration with several versions, decided by 0.1 or since, can change kind, and so can the
  monthly figures it counts in.

- Tokens delegated to an assistant can also read the finding taxonomy (`outcomes:read`) and the
  deployment settings (`settings:read`), within what the user's own roles allow.
- **Upgrade note: the `verifier` role loses `decisions:inspect`** and gets `decisions:instruct`
  instead. Officers, and assistants acting for them with a delegated token, now receive the officer
  view from `POST /v1/decisions`, `GET /v1/decisions/{id}` and `GET /v1/decisions`, not the full
  view. A client that read `result`, `baseline_channel` or `plugin_calls` as a verifier must read
  `reasons` and `services_unavailable` instead. Whoever needs the full view needs a role with
  `decisions:inspect`, such as `auditor`, and not the `verifier` role.
- **`decisions:instruct` takes precedence over `decisions:inspect`** on every route that returns a
  decision. Delegated tokens may carry `decisions:instruct`.
- **Upgrade note: an account that combines `verifier` with any other role is refused.** That is
  `verifier` with `integrator`, `rule_author`, `rule_approver`, `risk_admin` or `auditor`. Every
  request such an account makes, and every request with a token it delegated before the upgrade,
  gets `403 role_conflict`, whose message and `details` name the roles and permissions in
  conflict. **The refusal covers everything the account does: one that combines an
  administration role with the officer role loses its administration too,** and cannot use the
  service to repair itself. Such an account could reconstruct the random draw the officer view
  hides, or learn it by deciding declarations it made up (ADR 0014).
  - **Before upgrading, find these accounts in the identity provider and split them:** an officer
    account with `verifier` alone, and a separate account for the other role, for those who need
    it. If one is refused after the upgrade, the fix is in the identity provider (remove a role or
    create the second account, then sign in again); with development sign-in, mint a new token
    without one of the roles.
  - No role is dropped silently. Each refusal is one `access_denied` warning in the access log,
    with code `role_conflict`, the subject, the roles and the permissions.
  - The rule is on permissions: `decisions:instruct` with any of `decisions:create`,
    `decisions:inspect`, `decisions:verify`, `rules:read`, `rules:write`, `rules:approve`,
    `rules:pause`, `policies:read`, `policies:write`, `policies:approve` or `audit:read`.
    Combinations without `verifier` are unaffected. `portorium dev-token` refuses to mint a
    refused role set. See `SECURITY.md`.
- The quickstart's officer reads the officer view, and the auditor shows the random draw.
- The signal request sent to plugins includes `declaration.documents`. This is an additive change
  within plugin contract version 1; plugins must ignore request fields they do not read.
  `docs/plugins.md` adds a checklist for plugins that fetch a reference.
- A NUL character in a party name, a line description or a unit is refused with 422. PostgreSQL
  cannot store one, so such a declaration used to fail with a 500 and none was ever stored.
- `POST /v1/decisions` refuses, with 422, a declaration whose snapshot would not read back
  unchanged, so no stored decision can become unverifiable. A stored decision whose snapshot no
  longer reads back is reported as 409 `stored_decision_unreadable` and logged, not as a 500.
- `POST /v1/decisions/{id}/verify` makes a third check: a decision's rows in the decision index
  must be exactly those its stored result gives. A missing, extra or different row is a
  `mismatch`, with differences named `index.rule_set`, `index.decision_facts`,
  `index.decision_rule_hits`, `index.decision_signal_scores`, or `index.inputs` when the decision
  cannot be indexed. These names are stable. Each decision is checked against the derivation
  version its fact records, and an index-only mismatch does not add `engine_version`. A decision
  whose stored result was rewritten now also reports the index rows that no longer match it.
- **A declaration is inspected once.** Opening an inspection of a declaration whose inspection is
  signed answers `409 report_exists` with the report to revise, unless a version with a control
  outcome was decided after the version its last report inspected: that version is then opened
  as the next revision (`opening.via: "newer_controlled_version"`). An inspection now carries its
  `revision`, what it `revises` and, once signed, its `report_id`; its draft carries the declared
  `outcome`.
- **Such a declaration waits again.** It reappears in the waiting list, waiting since its newer
  controlled version, and "start next" opens it as the next revision, as a direct opening does; it
  no longer has to be opened directly. A direct opening locks the same row as "start next".
- **The example findings list's search words.** `examples/taxonomy/findings-v1.json` gains the
  everyday words officers write, in English and French (undervalued, too cheap, inflated,
  proforma, misclassified, wrong origin, transshipment, shortage, extra units, hidden goods,
  concealed, goods not declared, smuggled, knock-off, pirated, drug and weapon names, antique,
  inconsistent, do not match, unsigned...), and loses generic words that drew unrelated sentences
  ("documents" alone, "other", "autre", "hidden", "not declared", "trop bas", "manque"). Only
  search words change; loading it makes a new findings-list version.
- `docs/decision-policy.md` now states that an amendment keeps its draw but is selected against
  the rate of its own segment, so an amendment into a segment with a lower rate can leave that
  version unselected (it is still held at its standing, above), and that a declaration lodged
  under a new identifier gets a new draw and no standing. Deployments should not invalidate a
  declaration once a control has been notified until the control has been performed.

### Fixed

- **A decision's audit entry binds what the database stored.** Its JSON columns are read back,
  in the same transaction, before the hashes of the audit entry and the index rows are derived
  from them. An untampered decision whose plugin answered `-0.0` as a score, or whose plugin-call
  record held a number PostgreSQL's JSONB stores differently (`1e+22`), verified as a mismatch.
  Where plugin answers enter, scores and confidences turn `-0.0` into `0.0` and refuse non-finite
  values.

## [0.1.0] - Unreleased

The first version: the decision core as an API service. There is no user interface yet.

### Added

- **Canonical declaration model.** One country-neutral shape for a declaration and its lines.
  Amendments are separate versions of the same declaration.
- **Rule expression language.** Rule conditions as JSON trees with five node types (`comparison`,
  `all_of`, `any_of`, `not`, `rule_ref`), ten operators and a catalogue of 29 features computed from
  the declaration. Evaluation fails closed on missing data, unknown features and incompatible
  operators. See `docs/rule-language.md`.
- **Rule lifecycle.** Versioned rules with the statuses draft, in review, rejected, active, paused,
  superseded and retired. A published version never changes. Only its author can edit a draft, and
  the author or submitter of a version cannot approve or resume it.
- **Decision policy as data.** A versioned policy document defines the channels, the control types,
  the signal thresholds and the random control group. The creator of a policy cannot approve it.
  See `docs/decision-policy.md`.
- **Decision engine.** Signals are composed, not averaged: the strictest channel that anything calls
  for wins, rule hits take precedence over signal thresholds within a channel, and a mandatory rule
  sets a floor on the control type.
- **Random control group.** A draw for every declaration from an HMAC of the declaration identifier
  and a secret seed, with per-segment rates. The outcome before selection is kept as the baseline.
- **Stored, replayable decisions.** `POST /v1/decisions` is idempotent per declaration version and
  stores everything needed to reproduce the decision. `POST /v1/decisions/{id}/verify` compares the
  stored decision, its policy and its rule versions with the hashes recorded in the audit log, then
  re-runs the engine on the stored inputs.
- **Two views of a decision.** A caller with `decisions:read` only (the `integrator` role used by
  connectors) receives the outcome. The reasons (snapshot, baseline, rule hits, signals, random
  draw) need `decisions:inspect`.
- **Hash-chained audit log.** Every state change appends an entry in the same transaction, and the
  chain can be verified. On PostgreSQL, triggers refuse changes to the audit log and to decisions,
  the removal of rule and policy versions, and changes to published rule content and to policy
  documents. A role that owns the tables can remove these protections; see `SECURITY.md`.
- **Authentication and authorisation.** OIDC bearer tokens with pinned algorithms, six roles
  (`integrator`, `verifier`, `rule_author`, `rule_approver`, `risk_admin`, `auditor`) mapped to
  permissions, enforced in the API layer. Refused requests are logged. A development sign-in mode
  for evaluation and tests.
- **Plugin registry and contract version 1.** Plugins are separate services registered by manifest.
  Signal providers are called in parallel during a decision, each within its `timeout_ms`; a failing
  or unusable plugin never fails the decision. Platform-signed service tokens, and read-only
  delegated tokens for assistants, with the public key published as a JWKS. See `docs/plugins.md`.
- **Reference plugin.** `examples/plugins/value_outlier`, a minimal signal provider.
- **Command line.** `portorium serve`, `portorium db upgrade` and `portorium dev-token`.
- **Packaging.** A container image (`Dockerfile`), an evaluation stack (`compose.yaml`) and database
  migrations for PostgreSQL.
- **Project files.** Contribution guide, code of conduct, security policy, governance, continuous
  integration on Python 3.12 and 3.13 and against PostgreSQL 17.

[0.1.0]: https://github.com/FrancoisChastel/Portorium/tree/main
