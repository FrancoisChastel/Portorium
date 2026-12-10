# Architecture

Portorium answers one question for every customs declaration: which channel does it go to, with
which control, and why. This document describes how version 0.1 is built and the reasons behind its
shape.

## Context

```mermaid
flowchart LR
    DS[Declaration system] -- declaration --> C[Connector]
    C -- POST /v1/decisions --> CORE[Portorium core]
    CORE -- channel, control type, rationale --> C
    CORE -- POST /v1/signals --> SP[Signal providers<br/>ML, documentary control,<br/>classification, valuation]
    U[Officers] -- delegated token --> AS[Assistants<br/>legal, data]
    AS -- read context --> CORE
    IDP[Identity provider] -- OIDC tokens --> CORE
    CORE --- DB[(PostgreSQL)]
```

The core is one stateless API service in front of PostgreSQL. It owns four things: rules, the
decision policy, decisions and the audit log. Everything else is a plugin reached over HTTP; see
[plugins.md](plugins.md).

## Principles

1. **Compose, never average.** Each risk layer produces its own signal. The policy combines them in
   strictness order, so a high-confidence rule hit is never diluted by a low statistical score.
2. **Reproducible decisions.** A past decision can be recomputed from what is stored with it.
3. **A true random control group.** It is the only unbiased sample an administration has; rule and
   model performance is only meaningful measured against it.
4. **Rules are hypotheses.** Each has an author, a stated hypothesis, a validity window and an
   approver who is someone else.
5. **AI advises.** Plugins score and explain. They never publish a rule or decide a channel.
6. **Integrity is structural.** Separation of duties, unpredictable sampling and a tamper-evident log
   are properties of the system, not screens that can be bypassed.
7. **Country-agnostic.** Channels, control types, offices and rates are data.

## Components

| Package | Responsibility |
|---|---|
| `declarations` | The canonical declaration model, which connectors translate into; reading a declaration as a whole, and searching declarations by the start of their identifier ([below](#reading-declarations)) |
| `rules` | Expression language, feature catalogue, evaluator; rule versions and their lifecycle |
| `decisions` | Policy document, sampler and the pure engine; policy versions; stored decisions and replay |
| `index` | The decision index: narrow append-only rows per decision, the control-group unit, the amendment flag and the repair command |
| `outcomes` | The finding taxonomy and its versions; see [outcomes.md](outcomes.md) |
| `inspections` | Inspection drafts: hash-chained events, their pure fold and checks, ownership, lists and "start next"; see [inspections.md](inspections.md) |
| `reports` | Signed inspection reports: frozen inputs, the pure builder and renderer, the platform's signature, verification, revisions, and the latest report of each declaration for statistics; see [reports.md](reports.md) |
| `statistics` | Rule, threshold and control-group statistics against the random control group: pure interval and figure functions, the reads that feed them as of a time, and the analysts' routes; see [statistics.md](statistics.md) |
| `configuration` | Deployment settings: languages, labels, inspection sections and checklists, and their versions; see [settings.md](settings.md) |
| `plugins` | Contract, registry, signal client, delegated tokens |
| `audit` | Hash-chained append-only log |
| `auth` | Token verification, roles and permissions, platform signing keys |

### The declaration's documents

A declaration can list the documents lodged with it, in `documents`: at most 200 entries, in the
order they were lodged, and never the same entry twice.

| Field | Rule |
|---|---|
| `kind` | `invoice`, `packing_list`, `transport_document`, `certificate_of_origin`, `licence` or `other`. The list is closed and international; a national form is `other` |
| `number` | As printed on the document, in any script: 1 to 64 characters, at least one of them visible |
| `date` | Optional, `YYYY-MM-DD`. It is read like the model's other dates (`registered_on`): a datetime at midnight (`2026-06-10T00:00:00Z`) or a Unix timestamp is also accepted, and stored as `YYYY-MM-DD` |
| `issuer` | Optional, 1 to 256 characters, under the same rule as `number` |
| `reference` | Optional. An absolute URI that identifies the file where the declaration system keeps it. See below |
| `sha256` | Optional. The SHA-256 of the file, 64 lowercase hexadecimal characters |

`number` and `issuer` may not contain control characters, zero-width characters (U+200B to U+200D,
U+2060, U+FEFF), bidirectional embeddings, overrides and isolates (U+202A to U+202E, U+2066 to
U+2069), or line and paragraph separators (U+2028, U+2029). The left-to-right and right-to-left
marks (U+200E, U+200F) are allowed, because right-to-left numbers need them.

**References.** A reference is stored for ever with the decision and sent to every signal provider,
so it must be a stable identifier of the file, never a capability URL such as a pre-signed or
tokenised link. It is refused when it contains a user name or password, a query string or a
fragment, even an empty one. Its scheme must be one of `PORTORIUM_DOCUMENT_REFERENCE_SCHEMES`
(`https,urn` by default). It is stored in normalised form, following the WHATWG URL Standard:

- the scheme and the host are lowercased, while the rest keeps its case;
- spaces and non-ASCII characters in the path are percent-encoded;
- `.` and `..` segments are removed;
- a default port (`:443` for `https`) is dropped;
- an empty path becomes `/` (`https://files.example` is stored as `https://files.example/`);
- tabs and newlines are removed, and so are leading and trailing spaces and control characters;
- an internationalised host is converted to punycode (`xn--...`);
- numeric host forms are rewritten (`https://0x7f.1/` is stored as `https://127.0.0.1/`).

Two references that normalise to the same string are the same reference. The 2048-character limit
applies to the normalised form, which is what is stored: percent-encoding can make it several times
longer than what was sent.

The accepted schemes are checked by `POST /v1/decisions`, not by the model. The model is pure and
has no settings, and it also reads stored snapshots, which must stay valid whatever a deployment
accepts later. The check is made only when a declaration version is decided for the first time:
resubmitting a version already decided returns the stored decision, even if the setting has since
been narrowed. A reference with another scheme gets 422 `invalid_request` with the path of the
field.

The core keeps what identifies each document, not the file, and never fetches a reference.
Connectors fill the list in. It is empty when the declaration system lists none. A snapshot stored
by 0.1 has no `documents` key: it reads as an empty list, so resubmitting such a declaration is not
a conflict, but the API returns the snapshot as it was stored, without the key. Documents are part
of the declaration's content: different documents, or the same documents in another order, under
the same version are a conflict, like any other change.

Stored files, officers' photos and documentary control are planned for 0.3.

### The kernel

The expression evaluator, the sampler and the engine are pure functions: no database, no network,
no clock. `decide(declaration, rules, signals, policy, seed, seed_id)` always returns the same
`DecisionResult` for the same arguments, and `hold(result, standing, policy)` raises it to what the
declaration's lower versions were given (`standing_of` derives that standing from their stored
outcomes, [ADR 0015](adr/0015-a-control-once-ordered-stands.md)). The service layer around them
gathers the arguments and stores the result. This split is what makes replay honest: replay calls
the same functions with the stored arguments.

## How a decision is made

```mermaid
sequenceDiagram
    participant X as Connector
    participant A as API
    participant P as Signal providers
    participant E as Engine (pure)
    participant D as Database
    X->>A: POST /v1/decisions (declaration)
    A->>D: active policy, existing decision?
    A->>D: effective rule versions
    par one call per enabled provider
        A->>P: POST /v1/signals
        P-->>A: scores, or timeout / error
    end
    A->>E: decide(declaration, rules, signals, policy, seed)
    E-->>A: outcome, baseline, basis, hits, random draw
    A->>D: lock the audit chain, check the version order, read the lower versions
    A->>E: hold(result, standing of the lower versions, policy)
    A->>D: decision + audit entry + index rows (one transaction, under the lock)
    A-->>X: decision
```

1. **Idempotency.** A decision is keyed by `(declaration_id, version)`. Sending the same version
   again returns the stored decision. Sending different content under the same version is refused:
   an amendment carries a version higher than every version decided (`409
   version_out_of_order` otherwise, checked before plugins are called and again under the lock).
2. **Effective rules.** Rule versions that are active, inside their validity window and in scope for
   the declaration's office and flow.
3. **Signals.** Each enabled signal provider is called in parallel with its own timeout. A failure is
   recorded and does not stop the decision.
4. **Composition.** From the strictest channel down, the first channel that anything calls for wins.
   Within a channel, rule hits take precedence over signal thresholds. A mandatory rule's control
   type is a floor. If nothing fires, the default outcome applies.
5. **Random control group.** A draw is made for every declaration, from its id and a secret seed.
   A selected declaration is raised to at least the sampling channel. The outcome it would otherwise
   have had is kept as the baseline, so the control group can be analysed without bias.
6. **Standing.** The audit chain's lock is taken (on SQLite, by writing its head, which takes the
   single write lock) and kept to the commit, so the decisions of a declaration are taken one at a
   time. The version order is checked again, and the outcome's channel and control type are each
   raised to at least the strictest any lower version was given. The outcome before is kept as
   `unheld` ([ADR 0015](adr/0015-a-control-once-ordered-stands.md)).
7. **Persistence.** The decision, its audit entry and its rows in the decision index are written in
   one transaction. The decision's JSON columns are read back from the database before its audit
   entry and its index rows are derived from them, so the hashes the audit entry binds are those
   of what verification will read: a database may not keep every number as it came (PostgreSQL's
   JSONB stores `-0.0` as `0.0` and `1e+22` as an integer).

The exact algorithm is specified in [decision-policy.md](decision-policy.md) and the rule semantics
in [rule-language.md](rule-language.md).

## What a decision stores

| Stored | Why |
|---|---|
| Declaration snapshot | The exact input, including amendments as separate versions |
| Evaluated rule versions (all, not only hits) | Rule content is immutable per version, so the rule set can be reloaded |
| Signals received and one record per plugin call | What each plugin said, its model version, and which ones failed |
| Policy version | Policies are immutable once approved |
| Seed identifier, segment, rate, draw | The random selection can be recomputed by whoever holds the seed |
| Outcome, baseline, basis, rule hits with triggers | The rationale: an auditor sees all of it, an officer the rule hits and met thresholds |
| Standing and unheld outcome, in the result, when a lower version was given a control; the unheld control type also as a column, `unheld_control_type` | What the outcome may not go below, and what the version's own content and draw gave; the column is for the waiting list, and verification checks it against the result |
| Engine version | Which code produced it |

`POST /v1/decisions/{id}/verify` makes three checks and reports every difference it finds:

- **Binding.** When a decision is written, hashes of its snapshot, result, evaluated rule versions
  and plugin calls go into its audit entry, with its outcome, policy version and seed identifier.
  The audit entries of a policy and of a rule version carry a hash of their content. Verification
  recomputes these from the stored rows. A row that was changed afterwards no longer matches, even
  when it was changed consistently with itself.
- **Index.** The decision's rows in the [decision index](#the-decision-index) are derived again
  from the stored decision, with the derivation version its fact records, and must be exactly the
  rows stored. A missing, extra or different row is reported as a difference named
  `index.rule_set`, `index.decision_facts`, `index.decision_rule_hits` or
  `index.decision_signal_scores`, and a decision whose index cannot be derived as `index.inputs`.
  These names are stable. An index-only mismatch does not add `engine_version`: the index has its
  own version.
- **Standing.** For every decision an engine that holds stored (engine version `0.2.0.dev0` or
  later, by PEP 440) and for any result that has a standing, the standing is derived again from
  the declaration's lower versions and must be the one stored, a missing one counting as none;
  differences are named `standing.since_version`, `standing.channel`, `standing.control_type`,
  `standing.warnings`, or `standing.inputs` when the lower versions cannot be read. Decisions of
  0.1 were not held and are not checked; the engine version is bound by the audit entry, so
  rewriting it is a binding difference, and one that does not parse is not believed.
- **Unheld column.** `unheld_control_type`, which the waiting list reads, must repeat the stored
  result's `unheld` control type (empty without one); otherwise it is an `unheld_control_type`
  difference. This needs no seed.
- **Replay.** The engine is run again on the stored inputs, held at the stored standing, and must
  give the stored result. This
  needs the seed the decision was drawn with; when another seed is configured the answer is
  `seed_unavailable`, unless the binding or index check already found a difference.

### Who sees what

A decision has three views, and each caller gets exactly one of them:

| View | Contains | Needs | Who has it |
|---|---|---|---|
| **Officer** | Decision and declaration identifiers, declaration version, time, channel and control type; the **reasons**: each rule hit with its title and triggers, each signal that met a threshold, with its service and score, and the version a standing control stands since; the services whose call failed | `decisions:instruct` | officers (`verifier`) |
| **Full** | The summary, plus everything in the table above | `decisions:inspect` | rule authors, approvers, administrators, auditors |
| **Summary** | Decision and declaration identifiers, declaration version, channel, control type, policy version, time | `decisions:read` | a connector's `integrator` role |

The officer view takes precedence: a caller holding `decisions:instruct` gets it on every route
that returns a decision (creating, reading and listing decisions, and reading a declaration),
whatever other roles they hold. Otherwise
`decisions:inspect` gives the full view, and `decisions:read` alone the summary.

Decisions are read where their declaration is. A caller whose token names an office reads,
lists and verifies only the decisions of the declarations at that office, those whose latest
version was lodged there ([Security model](#security-model)): another office's decision is
`404 not_found`, and listing another office's declaration's decisions gives none, as for a
declaration that does not exist.

- **A connector** can submit any declaration it likes. It learns the outcome, not which rule fired
  or the draw; for a declaration nothing else raises, though, the outcome follows the draw, so
  connector accounts are kept to machines ([ADR 0014](adr/0014-officer-accounts-cannot-reveal-the-draw.md)).
- **An officer** learns what to check and why, but is not told whether a declaration was a random
  check ([ADR 0013](adr/0013-officer-view-not-labelled.md)). The officer view holds no baseline, basis,
  random draw, seed, evaluated rules or declaration snapshot, and no reason's recommended channel,
  control type, mandatory flag or threshold: a recommendation below the outcome would reveal that
  the draw raised it. A signal that met several thresholds is one reason. The reasons are computed
  from the stored result and its policy version, and a rule hit the policy does not define is left
  out. A version held at a standing has a reason of kind `standing` ("since version N") whenever
  there is a standing, never only when it raised the outcome and never with what it holds: either
  would tell a draw from an amendment.

The officer view hides the draw. It does not make random checks undetectable: one exposure, the
inference from what an officer is shown, is accepted and documented (it shows in two places), and
a second is closed by refusing the accounts that would open it.

- **Inference from the outcome.** Under the composition algorithm a declaration reaches a stricter
  outcome only through a rule hit, a met threshold or the draw. An outcome stricter than its reasons
  would usually give is therefore a hint of a random check, and a controlled declaration shown with
  no reason is one. This cannot be closed without hiding the outcome, which the officer needs.
- **Inference from an amendment after a report** ([ADR 0015](adr/0015-a-control-once-ordered-stands.md)).
  A reported declaration waits again when an amendment's own outcome is a control. The draw is the
  same for every version, so an amendment with no reason of its own (only "control stands since
  version N") that brings the declaration back to wait was selected by the draw, and one that
  leaves it signed was not. Where an inspection stands (`waiting` or `signed`) shows it, on the
  declaration and in search results. It is the same inference in another place, accepted for the
  same reason, and limited and measured the same way: nothing to choose from, "start next" oldest
  first, and the random-check monitor.
- **Other roles, refused.** Whoever reads or changes rules or policies, reads the full view, the
  audit log or decision verification, or obtains a decision for a declaration they made up can
  tell the random checks apart: a reason's rule version gives its recommendation, the policy gives
  the random outcome, the audit log and verification record the baseline, and a made-up
  declaration no rule fires on is controlled exactly when the draw selects it. Those roles need
  what they hold, so an account may not combine them with the officer role (see "Roles that
  cannot be combined" below). A token an officer delegates reaches no more than the officer.
  `tests/api/test_officer_view.py` pins the inference and the routes a plain officer cannot reach.

## Reading declarations

The console is built around the declaration, so the API reads one whole:
`GET /v1/declarations/{declaration_id}`, with `decisions:read`. A declaration is the decisions taken
on its versions. Reading it puts them together and decides nothing new about what a caller may see:
each part comes from a view the routes above already give.

| Part | What it holds | Who gets it |
|---|---|---|
| `declaration` | The latest decided version, as it was stored: parties, lines, documents | Anyone with `decisions:read` |
| `versions` | Every decided version, newest first: its number, when it was decided, its channel's rank, and its decision in the caller's view ([Who sees what](#who-sees-what)); `view` says which: `officer`, `full` or `summary` | Anyone with `decisions:read` |
| `instruction` | What an inspection of the declaration follows: the officer view of its controlling decision, with the reasons of every version and the standing last, exactly as an inspection shows it, whoever reads it ([inspections.md](inspections.md#what-an-inspection-is-of)). Each reason says `from_version`, the version whose decision first gave it (its values are that version's, which may not be the version shown), and `key`, what its check is recorded under | `decisions:instruct` or `decisions:inspect`; `null` for `decisions:read` alone, which learns outcomes but not why |
| `inspection` | Where its inspection stands: `none`, `waiting` (with `waiting_since`, as in the waiting list), `open`, `paused` or `pending_external` (with the draft's `inspection_id` and `owner`), or `signed`; the latest report's `report_id`; and `declaration_version`, the version the draft is on, or else the one the latest report inspected | `outcomes:read`; `null` otherwise. The owner is withheld from a delegated token |

- **Offices.** A declaration is at the office of its latest version, on this route as on every
  other ([Security model](#security-model)). A token that names an office reads only the
  declarations at it; another office's declaration is `404 not_found`, as its inspections are.
- **Channel rank.** `{"rank": 1, "highest": 2}`: the channel's place in the policy it was decided
  under, from 0 for the default outcome to the strictest. The console colours a channel from it,
  never from its code ([ADR 0010](adr/0010-console-in-the-core-repository.md)). It depends on the
  channel and the policy only, so officers get it too; the waiting list's items carry it as well.
- **Identifiers** may hold `/`, so the route takes the rest of the path; send it percent-encoded.

```http
GET /v1/declarations/DEV-2026-000301
Authorization: Bearer <officer token>
```

```json
{
  "data": {
    "declaration_id": "DEV-2026-000301",
    "office": "OFF-01",
    "latest_version": 2,
    "view": "officer",
    "declaration": {"declaration_id": "DEV-2026-000301", "version": 2, "importer": {"…": "…"}, "line_items": ["…"], "documents": []},
    "instruction": {
      "id": "8c0e…", "declaration_id": "DEV-2026-000301", "declaration_version": 2,
      "decided_at": "2026-12-10T09:12:00Z", "channel": "red", "control_type": "physical",
      "reasons": [
        {"kind": "rule", "rule_id": "R-…", "version": 1, "title": "Passenger cars imported by a new importer", "triggers": ["…"], "key": "rule:R-…@1", "from_version": 1},
        {"kind": "standing", "since_version": 1, "key": "standing:1", "from_version": 2}
      ],
      "services_unavailable": [],
      "channel_rank": {"rank": 2, "highest": 2}
    },
    "versions": [
      {"version": 2, "decided_at": "2026-12-10T09:12:00Z", "channel_rank": {"rank": 2, "highest": 2},
       "decision": {"id": "8c0e…", "channel": "red", "control_type": "physical", "reasons": [{"kind": "standing", "since_version": 1}], "…": "…"}},
      {"version": 1, "decided_at": "2026-12-10T09:02:00Z", "channel_rank": {"rank": 2, "highest": 2}, "decision": {"…": "…"}}
    ],
    "inspection": {"status": "waiting", "waiting_since": "2026-12-10T09:02:00Z", "inspection_id": null, "owner": null, "report_id": null, "declaration_version": null}
  },
  "error": null,
  "meta": null
}
```

`GET /v1/declarations?q=DEV-2026-0003` finds declarations whose identifier starts with `q`, in any
case. Each comes once, by identifier: `declaration_id`, `latest_version` and when it was
`decided_at`, `office`, the `channel` and `control_type` an inspection of it follows with their
`channel_rank`, and `inspection_status` (`null` without `outcomes:read`). Results are paged with
`limit` (1 to 50, 20 by default) and `offset`, and `meta.total` counts them.

- `office` narrows them to one office. A token that names an office finds only its own, and asking
  for another is `403 outside_office`.
- `importer` narrows them to one importer's identifier. It needs the full view of decisions
  (`decisions:inspect` without `decisions:instruct`): `403 forbidden` otherwise.
- On PostgreSQL an index on `lower(declaration_id)` serves the prefix (migration 0009). Every
  declaration that matches is counted, so a prefix of one or two characters reads more.

**What a search shows an officer** ([ADR 0013](adr/0013-officer-view-not-labelled.md)):

- **No reasons, and no count of them**, as in the waiting list: nothing in the results tells a
  declaration with no reason from one with several. Like the declaration itself, the results label
  no random check but do not hide every one: an inspection status that says `waiting` for an
  amendment after a report is the inference described in [Who sees what](#who-sees-what).
- **The channel and the control type, shown.** They are the outcome that the officer view of the
  declaration and the waiting list already show, and ADR 0013 keeps the outcome visible because the
  officer needs it. A search does not let an officer pick what to inspect: "start next" serves the
  oldest declaration waiting, and opening any other needs a reason, which the audit log records and
  analysts compare. Hiding the outcome in the results would hide nothing that one more click does
  not show, and would make the search harder to use.
- **No filter by trader.** An officer finds a declaration by its number and chooses what to
  inspect with "start next", not by importer; the waiting list names no trader either. Analysts
  and auditors may filter by importer.

## The decision index

Statistics need to count decisions by segment, rule version or signal without opening the JSON of
every stored decision. The index holds the same facts in narrow, append-only tables, written in
the transaction that stores the decision: if writing the index fails, the decision is not stored.

| Table | One row per | Holds |
|---|---|---|
| `rule_sets` | Distinct set of rule versions evaluated together | Its members, keyed by the SHA-256 of the sorted list. Shared by every decision that evaluated that set, and inserted only if missing |
| `decision_facts` | Decision | Declaration id and version, `decided_at`, policy version, rule set, the draw's `segment`, `rate` and `selected`, the baseline and final channel and control type, the basis layer, the `index_version` the rows were derived with, and since version 2 `standing_since_version`, the version a held decision's control stands since |
| `decision_rule_hits` | Rule hit | Rule id and version, recommended channel and control type, `mandatory`. Hits outside the policy's vocabulary are included |
| `decision_signal_scores` | Score received, signal the policy expected and did not get, or plugin call that gave neither | Plugin id, signal, score (none when not received), the plugin call's status (none when it was not called), and `threshold_met`: whether the score meets at least one of the decision's policy's thresholds on that signal |

Foreign keys tie each fact to its decision and its rule set, and each rule hit and signal score
to its fact. Every row follows from the stored decision and its policy's signal thresholds through
one pure function, `index_rows`, which reads only the stored fields it uses. The live writer,
verification and `portorium index backfill` call it; migration 0004 carries a frozen copy that
backfills decisions stored before the index existed, and a test checks that both give the same
rows. The derivation is versioned (`index_version`, today 2, which added the standing): a later
change adds a version, and each decision keeps verifying against the version it was indexed with.
Facts written before migration 0008, including those 0004 backfilled, are version 1. Indexes
serve the queries statistics make: facts by `decided_at`, by segment and by declaration, selected
facts by declaration (a partial index), hits by rule version, scores by signal.

Every query on the index takes `as_of` and reads only decisions taken by then. The tables are
append-only and every fact carries its `decided_at`, so a figure for a past `as_of` gives the same
answer later, once the decisions in flight at that moment have been written: a decision is timed
before its plugins answer, so for up to the longest plugin timeout (30 seconds at most).

### The unit of the control group

The draw is `HMAC-SHA256(seed, declaration_id)`: every version of a declaration gets the same draw
under the same seed. A version is selected when the draw is below the rate of its own segment
under the policy it was decided with. So an amendment that changes a field the policy segments
by, or a policy that changes the rate, can select one version and not another; a new seed gives a
new draw.

An amendment must not take a declaration out of the control group, so `control_group(session,
as_of)` counts a declaration as a member if **any** of its versions decided by `as_of` was
selected, once, at its **first selected version**. That version's segment and rate give its
weight, since that is the probability it was drawn with. Its outcome is the latest inspection of
the declaration, at any version, recorded by `as_of`; a member without one is non-response, not
clean. Signed reports supply it, through a typed parameter the caller passes in
(`InspectedVersions`, so the index does not import reports): for each declaration, the version
its latest report revision signed by `as_of` inspected, and its result; the query keeps at most
one per declaration. A member whose latest report is `not_performed`, or inspected a version
earlier than its first selected version, is non-response too. A report on a declaration that was
never drawn adds no member.

### Amendments after a control channel

`amended_after_control(session, as_of)` lists the declarations that have a version decided after
an earlier version received a control channel (any channel but its policy's default), with the
first such version and the latest one after it: their channels, segments and selection. An
amendment into a segment with a lower rate can unselect the new version, and one that changes
what a rule tests can avoid it. Since ADR 0015 neither lowers the decision, whose channel is held
at the earlier control (so the later channel listed is that control, or stricter), but each is
still an attempt worth an analyst's look. Statistics are protected by the rule above. The list
detects; it changes nothing.

### Upgrading to 0004

- **Stop every instance of the previous version before migrating, and run none after.** A decision
  an older instance writes has no index rows, and verification reports it as a mismatch.
- The migration runs in **one transaction**: it creates the tables, indexes every stored decision
  and then builds the secondary indexes. If a stored decision cannot be read, it stops, names the
  decision and changes nothing.
- The service's database role needs `SELECT` and `INSERT` on `rule_sets`, `decision_facts`,
  `decision_rule_hits` and `decision_signal_scores`, and nothing more.
- `portorium index backfill` indexes any decision stored without index rows, oldest first, and can
  be run again safely. Use it if an older instance wrote decisions during or after the upgrade.

## Inspections

An officer records what an inspection found in a **draft**, opened on a decision and owned by that
officer until it is signed into a report ([below](#signed-reports)). The draft is the fold of an
append-only, hash-chained log of events that belongs to the inspection: a pure reducer turns the
events into the draft, and pure functions rank the finding types a correction proposes, check
findings against the taxonomy in force at opening, and list the problems and the blockers to
signing. Reading an inspection verifies its chain and folds it again.

```mermaid
sequenceDiagram
    participant O as Officer
    participant A as API
    participant K as Kernel (pure)
    participant D as Database
    O->>A: POST /v1/inspections/{id}/events (expected_sequence, event)
    A->>D: lock the inspection, read its events
    A->>K: verify the chain, fold the events
    A->>K: complete and check the event, apply it
    A->>D: append the event, move the head (one transaction)
    A-->>O: the inspection, its problems and its new sequence
```

- **Only opening, taking over and signing are audited.** Drafting appends to the
  inspection's own chain, so autosaves never wait for the audit log's lock.
- **An inspection is of a declaration.** It is opened on the latest decided version and follows
  it when a standing holds it, otherwise the strictest outcome among the versions, so an amendment
  never lowers the control. It shows the reasons of every version up to the one it is on. A
  version held at a lower version's control brings a reported declaration back to the waiting list
  only if its own outcome, before the standing, was a control.
- **Optimistic concurrency.** Each write names the sequence the client last saw; a stale write gets
  `409 inspection_changed`.
- **The owner writes.** Another officer takes over with a reason. An office claim in the token
  limits an officer to the declarations at that office: those whose latest version was lodged
  there. Delegated tokens only read.
- **The officer decides.** Findings come from corrections, from proposals a signal provider made
  with its answer, and from the officer; each records where it came from and what the officer
  decided. Reasons are checked one by one and never pre-answered.
- **No draw.** An inspection embeds the officer view of its controlling decision, with every
  version's reasons, whoever reads it, and the waiting list carries no reasons; "start next"
  serves the oldest declaration first, and opening another one needs a reason, which the audit
  log records.

## Signed reports

Signing freezes an inspection into one report row, in one transaction with the inspection's last
event (`signed`), its move to `signed` and the audit entry `inspection.signed`. The report is
built from the frozen inputs by a pure, versioned function, signed with the platform key, and can
be verified later like a decision.

```mermaid
sequenceDiagram
    participant O as Officer
    participant A as API
    participant K as Kernel (pure)
    participant D as Database
    O->>A: POST /v1/inspections/{id}/sign (expected_sequence)
    A->>D: lock the inspection, read its events
    A->>K: fold, check the blockers, apply the signed event
    A->>K: freeze the inputs, build the report, hash it
    A->>A: sign the hash (platform key, JWS)
    A->>D: signed event, report row, inspection signed, audit entry (one transaction)
    A-->>O: the report, rendered in the official language
```

- **Frozen inputs.** The folded draft, the documents checked, the times, the versions of the
  taxonomy, settings, policy and report builder, the chain's head and the signer. The report reads
  nothing else but the taxonomy and settings versions they name.
- **Code-based JSON.** The report holds codes and values. `render` gives the words in the
  official report language, or a courtesy translation flagged `official: false`.
- **Verification** builds the report again with the builder version it names and checks both
  hashes, the documents it is worded with, the signature, the audit entry and the inspection's
  chain; differences are named `report.*`. The keys a signature is checked with are
  configuration, never a table: the current key, the retired keys and the ids of lost keys, whose
  reports alone answer `key_unavailable`.
- **Revisions.** A correction opens a new draft seeded from the last report, and signing it gives
  revision n + 1, which supersedes revision n. Both are kept; PostgreSQL triggers refuse any change
  to a report.

See [reports.md](reports.md) and [report-signatures.md](report-signatures.md).

## Statistics

Every rule version and signal threshold is measured against the random control group, as of a
time, from the decision index and the signed reports: nothing is aggregated in advance.

- **Pure functions** compute every figure: Wilson's interval (on Kish's effective sample size when
  weighted), Miettinen and Nurminen's interval for a lift, Newcombe's and Welch's for the
  random-check monitor, the weights and the minimum. The reads that feed them (`queries.py`,
  `flags.py`, `inspected.py`) only read.
- **The control group** comes from `control_group` with the reports' `inspected_versions` seam,
  so membership, weight and non-response follow [the unit above](#the-unit-of-the-control-group).
- **Lift** is hybrid by default (the census of what a rule flagged, over the control group's rate
  within the control type performed) and control-group-only for a rule of the default channel.
  Random checks are a reference only at the policy's random control type, and a rule is measured
  only on the random checks it could have flagged. Every figure carries its interval, counts and
  response rate, and is withheld below a minimum that no request can lower.
- **Officers never see them:** every route needs `rules:read` and refuses `decisions:instruct`.
  The random-check monitor answers per month that has ended and never shows a group of fewer than
  five officers, directly or by subtraction.

See [statistics.md](statistics.md) and [ADR 0007](adr/0007-performance-against-the-control-group.md).

## Governance of change

Rules, policies, finding taxonomies and deployment settings follow the same pattern: a draft is
written by one person and takes effect only when a different person approves it.

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> in_review: submit
    in_review --> active: approve (not the author)
    in_review --> rejected: reject
    active --> paused: pause (emergency lever)
    paused --> active: resume (not the author)
    active --> superseded: a newer version is approved
    active --> retired: retire
    paused --> retired: retire
```

A published rule version never changes; an edit is a new version. Only its author can edit a
draft. Pausing needs one person because it only ever reduces what the system does; resuming needs
an approver who neither wrote nor submitted the version. Retiring also needs only one person.

Two things this governance does not do in version 0.1: rule approval and policy approval are not
serialised against each other, so a rule can become active just after a policy that no longer
defines its channel or control type took effect (the engine sets such a hit aside and reports it
as a warning on the decision); and pausing or retiring a rule that others reference makes those
references unknown, so the referencing rules stop firing, without a warning from the API.

## Security model

- **Authentication.** Users and service accounts sign in with the administration's identity provider
  (OIDC). The core verifies each token's signature, issuer, audience and expiry, with the accepted
  algorithms pinned.
- **Authorisation.** Enforced in the API on every route, from a static role-to-permission table
  (below). Separation of duties is checked on identity, not on role. An account that combines the
  officer role with one that reveals the random draw is refused outright. Refused requests are
  logged.
- **Offices.** A token may name the office its user works at (`PORTORIUM_OIDC_OFFICE_CLAIM`). A
  declaration is at the office of its **latest decided version**: an amendment that names another
  office moves it there. A token that names an office reads and finds only the declarations at
  that office, with their decisions, and the waiting list, "start next" and direct opening follow
  the same rule. An inspection already being drafted stays with its owner, at the office it was
  opened at, and so does its report. A token without the claim has no office restriction, and
  one whose claim cannot be read is refused.
- **Plugins.** The core signs short-lived tokens bound to one plugin. Tokens delegated to an
  assistant on a user's behalf are read-only. No secret is shared with a plugin. A plugin's address
  is checked against the allowlist when it is registered and again before every call.
- **Sampling.** The seed is a secret; decisions record only its identifier. Without it, selection
  cannot be predicted or avoided by resubmitting.
- **Audit.** Each entry includes the hash of the previous one. Altering or removing an entry breaks
  the chain, which `GET /v1/audit/verify` detects. On PostgreSQL, triggers also refuse changes to
  the audit log, to decisions, to the decision index, to published rule
  content, and to policy, taxonomy and settings documents. Neither stops a role that owns the tables: it can remove the triggers and rewrite the
  unkeyed chain consistently.
- **Inspections.** Each inspection's events form their own hash chain, which reading verifies. On
  PostgreSQL, triggers keep the events append-only and chained, let an inspection change only by
  appending an event, and freeze a signed inspection.
- **Reports.** A report's hash is signed with the platform key (a compact JWS anyone can check
  with `/.well-known/report-keys.json`) and recorded in the audit log with the hash of its frozen
  inputs and the head of its inspection's chain. Only keys the configuration names are trusted;
  retired keys are published apart from the token JWKS. On PostgreSQL, triggers refuse any change
  to a report and any report not written as its inspection is signed. The intelligence list is
  never shown to officers.
- **Limits.** No rate limiting and no circuit breaker around plugins; a slow plugin delays each
  decision up to its timeout; every audited write takes one lock on the audit head, which
  serialises them (drafting an inspection is not audited and does not take it); the interactive
  documentation is open in development mode.
- **Errors.** Responses carry a stable code and message, never exception text.

See `SECURITY.md` for reporting and the operator hardening checklist.

### Roles and permissions

The table is `src/portorium/auth/permissions.py`. A delegated token carries at most the permissions
in the last column, and never more than its user's roles grant. `decisions:instruct` takes
precedence over `decisions:inspect`, so a token delegated by an officer gets the officer view.

| Permission | integrator | verifier | rule_author | rule_approver | risk_admin | auditor | delegated |
|---|---|---|---|---|---|---|---|
| `decisions:create` | ✓ | | | | | | |
| `decisions:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `decisions:inspect` (full view) | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `decisions:instruct` (officer view) | | ✓ | | | | | ✓ |
| `decisions:verify` | | | | | ✓ | ✓ | |
| `rules:read` (also statistics and the intelligence list, except for officers) | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `rules:write` | | | ✓ | | | | |
| `rules:approve` | | | | ✓ | | | |
| `rules:pause` | | | | ✓ | ✓ | | |
| `policies:read` | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `policies:write` | | | | | ✓ | | |
| `policies:approve` | | | | | ✓ | | |
| `outcomes:read` (reads the finding taxonomy, inspections and reports, and verifies reports) | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓, without owners, actors and signers |
| `outcomes:record` (opens, takes over, writes and signs inspections, and revises reports) | | ✓ | | | | | |
| `taxonomy:write` | | | | | ✓ | | |
| `taxonomy:approve` | | | | | ✓ | | |
| `settings:read` (reads the deployment settings) | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `settings:manage` | | | | | ✓ | | |
| `settings:approve` | | | | | ✓ | | |
| `plugins:read` | | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `plugins:manage` | | | | | ✓ | | |
| `plugins:use` | | ✓ | ✓ | ✓ | ✓ | | |
| `audit:read` | | | | | ✓ | ✓ | |

#### Roles that cannot be combined

A token whose roles grant `decisions:instruct` together with any permission that reveals or
shapes the draw is refused on every route with `403 role_conflict`, whether it is a development
token, the identity provider's or a delegated one
([ADR 0014](adr/0014-officer-accounts-cannot-reveal-the-draw.md)). The set,
`REVEALS_OR_SHAPES_THE_DRAW` in `src/portorium/auth/permissions.py`, is every permission whose
route returns rule or policy content, the full view, the audit log, verification, or a decision for
a declaration the caller chose: `decisions:create`, `decisions:inspect`, `decisions:verify`,
`rules:read`, `rules:write`, `rules:approve`, `rules:pause`, `policies:read`, `policies:write`,
`policies:approve` and `audit:read`. The rule is on permissions, not role names, so a role added
later is judged by what it grants, and a test requires every permission to be placed on one side.

| `verifier` with | Refused for |
|---|---|
| `integrator` | `decisions:create` |
| `rule_author` | `decisions:inspect`, `rules:read`, `rules:write`, `policies:read` |
| `rule_approver` | `decisions:inspect`, `rules:read`, `rules:approve`, `rules:pause`, `policies:read` |
| `risk_admin` | `decisions:inspect`, `decisions:verify`, `rules:read`, `rules:pause`, `policies:read`, `policies:write`, `policies:approve`, `audit:read` |
| `auditor` | `decisions:inspect`, `decisions:verify`, `rules:read`, `policies:read`, `audit:read` |

So `verifier` cannot be combined with any other role. Every pair without it may be held together,
for example `rule_author` with `rule_approver` (separation of duties still holds on identity) or
`auditor` with `risk_admin`. No role conflicts on its own. The token is refused rather than a role
dropped, so that an operator learns the account is wrong and splits it; the access log records
the refusal with the subject, the roles and the permissions.

## Data model

```mermaid
erDiagram
    RULE_VERSION {
        string rule_id PK
        int version PK
        json expression
        string status
    }
    POLICY_VERSION {
        int version PK
        json document
        string status
    }
    DECISION {
        string id PK
        string declaration_id
        int declaration_version
        json declaration
        json result
        json evaluated_rules
        json plugin_calls
    }
    AUDIT_LOG {
        int seq PK
        string actor
        string action
        string prev_hash
        string hash
    }
    PLUGIN {
        string id PK
        json manifest
        bool enabled
    }
    TAXONOMY_VERSION {
        int version PK
        json document
        string status
    }
    SETTINGS_VERSION {
        int version PK
        json document
        string status
    }
    DECISION_FACT {
        string decision_id PK
        string segment
        bool selected
        string rule_set_id
    }
    RULE_SET {
        string id PK
        json rules
    }
    DECISION_RULE_HIT {
        string decision_id PK
        string rule_id PK
        int version PK
    }
    DECISION_SIGNAL_SCORE {
        string decision_id PK
        int position PK
        string signal
        float score
    }
    INSPECTION {
        string id PK
        string decision_id
        string status
        string owner
        int last_sequence
        string last_hash
    }
    INSPECTION_EVENT {
        string inspection_id PK
        int sequence PK
        string kind
        json payload
        string hash
    }
    INSPECTION_REPORT {
        string id PK
        string inspection_id
        int revision
        string supersedes
        json frozen_inputs
        string report_sha256
        string signature
    }
    POLICY_VERSION ||--o{ DECISION : "decided under"
    RULE_VERSION }o--o{ DECISION : "evaluated in"
    DECISION ||--|| DECISION_FACT : "indexed as"
    RULE_SET ||--o{ DECISION_FACT : "evaluated"
    DECISION_FACT ||--o{ DECISION_RULE_HIT : "hit by"
    DECISION_FACT ||--o{ DECISION_SIGNAL_SCORE : "scored by"
    DECISION ||--o{ INSPECTION : "inspected by"
    INSPECTION ||--|{ INSPECTION_EVENT : "folded from"
    INSPECTION ||--o| INSPECTION_REPORT : "signed into"
    INSPECTION_REPORT |o--o| INSPECTION_REPORT : "supersedes"
```

## Deployment

- One container image for the API; PostgreSQL as the only stateful dependency.
- `compose.yaml` is an evaluation stack with development sign-in. It is not a production deployment.
- Production runs behind TLS, with the administration's identity provider, its own signing key and
  sampling seed, and a plugin host allowlist. A Helm chart is planned.
- Plugins are deployed and scaled separately from the core.

## What is deliberately not here yet

The rest of the learning loop (rule sandbox, overlap and pruning suggestions), a web console,
connectors, and asynchronous signals.
`ROADMAP.md` lists them in order. `docs/migration/feature-review.md` explains what was carried over
from the prototype this project grew out of, and what was left behind.

## Decision records

Choices with lasting consequences are recorded under [`adr/`](adr/).
