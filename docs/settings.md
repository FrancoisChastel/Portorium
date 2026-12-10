# Deployment settings

The deployment settings are the part of an administration's configuration that people read but
that never changes a decision: the languages the console speaks, the names and instructions of the
policy's channels and control types, what an inspection of each control type shows, its standard
checklist, and the official language of signed reports. The decision to hold them as versioned,
audited data is in [ADR 0011](adr/0011-settings-and-languages.md).

The implementation is in [`src/portorium/configuration/`](../src/portorium/configuration/):
`document.py` (the document and its validation) and `coverage.py` (the comparison with the policy),
which are pure, and `service.py` and `api.py` (versions, approval and the API). The checks on
localized text are shared with the finding taxonomy, in
[`localized.py`](../src/portorium/localized.py).

## Contents

- [Why settings are approved](#why-settings-are-approved)
- [The document](#the-document)
- [Languages](#languages)
- [Labels](#labels)
- [Control types](#control-types)
- [Intelligence categories](#intelligence-categories)
- [Validation](#validation)
- [Settings and the policy](#settings-and-the-policy)
- [Lifecycle of a settings version](#lifecycle-of-a-settings-version)
- [The example settings](#the-example-settings)

## Why settings are approved

The settings change no channel and no control type, so they are kept apart from the decision
policy: a wording fix does not need a new policy version. But the checklist, the inspection
sections and the report language change what a signed inspection report contains, so a change is
**written by one administrator and approved by a second**, like the policy and the taxonomy.

The standard checklist also matters for the random control group: officers are not told which
inspections are random checks, and an inspection that comes with no reason is still guided by the
checklist of its control type, so it is not done more lightly than the others.

## The document

A small but complete example: two languages, one channel and one control type.

```json
{
  "languages": {"enabled": ["en", "fr"], "default": "en"},
  "report_language": "en",
  "labels": {
    "channels": {
      "red": {
        "name": {"en": "Red channel", "fr": "Circuit rouge"},
        "instruction": {"en": "Examine the goods before release", "fr": "Examinez les marchandises avant la mainlevée"}
      }
    },
    "control_types": {
      "scanner": {
        "name": {"en": "Scanner inspection", "fr": "Contrôle au scanner"},
        "instruction": {"en": "Scan the goods", "fr": "Scannez les marchandises"}
      }
    }
  },
  "control_types": {
    "scanner": {
      "sections": ["documents", "seals", "scanner_result"],
      "checklist": [
        {"id": "image_matches_goods", "label": {"en": "Compare the image with the declared goods.", "fr": "Comparez l'image aux marchandises déclarées."}},
        {"id": "density_anomalies", "label": {"en": "Look for anomalies: unexpected densities, false walls.", "fr": "Recherchez les anomalies : densités inattendues, doubles parois."}}
      ]
    }
  }
}
```

| Key | Meaning |
|---|---|
| `languages.enabled` | The languages the deployment speaks: 1 to 16 language tags, each once. Tags are the taxonomy's: BCP 47 language tags in their common shape and canonical case, in ASCII: a language of two or three lower-case letters, an optional script of four letters with a capital first (`Hant`), and an optional region of two capitals or three digits (`en`, `ast`, `fr-CH`, `zh-Hant`, `es-419`, `sr-Latn-RS`). Other subtags (variants, extensions, private use) are not accepted. |
| `languages.default` | One of `enabled`. The console uses it when a text is not in the reader's language. |
| `report_language` | One of `enabled`. The official language in which inspection reports are signed and printed. |
| `labels.channels` | For each channel code, its `name` and `instruction`. Default: none. |
| `labels.control_types` | For each control-type code, its `name` and `instruction`. Default: none. |
| `control_types` | For each control-type code, what its inspection shows. See [Control types](#control-types). Default: none. |
| `intelligence_categories` | What an intelligence signal recorded with an inspection can be about. See [Intelligence categories](#intelligence-categories). Default: none. |

Channel and control-type codes follow the policy's pattern, `^[a-z][a-z0-9_]{0,31}$`. Unknown keys
are refused everywhere in the document.

## Languages

Every text a person reads is a map from language tag to text, as in the taxonomy. Unlike the
taxonomy, a text does not have to exist in every enabled language: an administration can enable a
language and translate it over several versions. But every text must:

- **be in the default language,** so the console always has something to fall back on;
- **be in the report language,** so a signed report is always complete in its official language;
- **use only enabled languages.**

The characters allowed are the taxonomy's (see [Languages in docs/outcomes.md](outcomes.md#languages)):
no control characters, Unicode bidirectional marks, or line and paragraph separators (U+2028,
U+2029), which could hide, reorder or break what a reader sees. Instructions may contain tabs and
line feeds; names and labels are single lines. Surrounding white space is removed, and a text made
only of invisible characters, such as zero-width spaces or a soft hyphen, counts as empty.

The user's choice of language in the console is kept in the browser; the deployment default
applies otherwise.

## Labels

A label gives a channel or a control type a `name`, shown wherever the code would otherwise
appear, and an `instruction`, which tells the officer what to do: for `scanner`, "Scanner
inspection" and "Scan the goods" ("Contrôle au scanner", "Scannez les marchandises"). Both are
required in a label.

Where a code has no label, the console shows the code itself.

## Control types

For each control type, the settings say what its inspection shows:

| Key | Meaning |
|---|---|
| `sections` | The parts of the inspection form, in the order shown, each at most once: `documents` (the declaration's documents, checked off), `scanner_result` (the scan result, entered by hand in 0.2), `physical_examination` (with its scope), `declarant_presence` (whether the declarant was present, and their acknowledgement), `seals` (seals broken and applied), `samples` (samples taken). Default: none. |
| `physical_scopes` | How far a physical examination went, for example full or partial unloading. Each is an `id` and a localized `label`. Required, with at least one scope, when `sections` has `physical_examination`; refused otherwise. At most 20. |
| `checklist` | The standard checklist, in order. Each item is an `id` and a localized `label`. Required, with at least one item, when `sections` is not empty. At most 50 items. Default: none. |

An `id` is a lower-case identifier, `^[a-z][a-z0-9_]{0,40}$`, unique among the scopes and among
the checklist items of its control type. The same id may be used in two control types. Reports
record ids, never the wording, so a report can be shown in any language the settings have.

**A control type that shows any section must have a checklist,** so that every inspection has
substance whether or not reasons were given (see
[Why settings are approved](#why-settings-are-approved)). A control type such as `none`, which
involves no inspection, shows no sections and needs no checklist: `{}` or
`{"sections": [], "checklist": []}`.

## Intelligence categories

An officer can record an intelligence signal with an inspection: a category and a note
([inspections.md](inspections.md#reason-checks-checklist-and-details)). The categories are the
administration's, in order, each an `id` and a localized `label`:

```json
"intelligence_categories": [
  {"id": "smuggling_route", "label": {"en": "Smuggling route", "fr": "Filière de contrebande"}},
  {"id": "other", "label": {"en": "Other", "fr": "Autre"}}
]
```

An inspection's signal must be about one of the categories of the settings in force when it was
opened. Settings without categories mean no intelligence signal is recorded. Ids follow the rule
of checklist ids, are unique, and reports record them, not the wording. At most 50.

## Validation

A document is refused, with a message that says where, when:

- a language tag, a code or an id does not have its expected form;
- a language is enabled twice, or the default or the report language is not enabled;
- a text is not in the default language or the report language, or is in a language that is not
  enabled;
- a text is empty or only invisible characters, too long, or contains a control or bidirectional
  character or a line or paragraph separator;
- a control type lists a section twice, shows sections without a checklist, has physical scopes
  without the `physical_examination` section, has that section without a scope, or repeats a scope
  or checklist id;
- an intelligence category id is listed twice;
- a limit is exceeded.

As in the taxonomy, every problem is reported at once, up to 20, with a count of the others.
Errors in the form of a value are reported first, on their own.

| Limit | Value |
|---|---|
| Languages | 16 |
| Channels labelled, control types labelled, control types configured | 64 each |
| Checklist items per control type | 50 |
| Physical scopes per control type | 20 |
| Intelligence categories | 50 |
| Name, scope label, checklist label | 200 characters |
| Instruction | 2,000 characters |
| Code | 32 characters |
| Checklist, scope or intelligence category id | 41 characters |

## Settings and the policy

The codes in the settings are **not** checked against the policy. Settings must be approvable
before a policy change (to label a control type the next policy adds) and after it (to catch up).

Instead, `GET /v1/settings/active` compares the active settings with the active policy and returns
the gaps as `warnings`:

| `problem` | `kind` | Meaning |
|---|---|---|
| `no_label` | `channel` or `control_type` | The policy defines the code; the settings do not label it. The console shows the code. |
| `label_not_in_policy` | `channel` or `control_type` | The settings label a code the policy does not define. The label is unused. |
| `no_configuration` | `control_type` | The policy defines the control type; the settings give it no sections and no checklist. |
| `configuration_not_in_policy` | `control_type` | The settings configure a control type the policy does not define. |

Each warning also carries the `code` and an English `message`. Channels come first, then control
types; codes missing from the settings in the policy's order, then codes the policy lacks in the
settings' order. The answer's `policy_version` names the policy they were compared with.

When no policy is active, `policy_version` is `null` and the warnings are those the settings show
on their own, for control types only: `no_configuration` for a control type that is labelled but
not configured, then `no_label` for one that is configured but not labelled.

```json
{
  "version": 3,
  "status": "active",
  "document_sha256": "5b0f…",
  "policy_version": 7,
  "warnings": [
    {"problem": "no_label", "kind": "channel", "code": "yellow", "message": "The policy's channel 'yellow' has no label."}
  ],
  "document": {"…": "…"}
}
```

## Lifecycle of a settings version

A settings version has one of four statuses: `draft`, `active`, `superseded` or `rejected`. It
follows the taxonomy's lifecycle.

| Step | Route | Who |
|---|---|---|
| Create a draft | `POST /v1/settings` | `settings:manage` |
| Approve: the draft becomes active and the previous active version becomes superseded | `POST /v1/settings/{version}/approve`, with an optional comment | `settings:approve`, and **not the person who created the draft** |
| Reject, with a comment | `POST /v1/settings/{version}/reject` | `settings:approve` |
| List the versions, newest first, paged with `limit` and `offset` | `GET /v1/settings` | `settings:read` |
| Read the active version, with its warnings | `GET /v1/settings/active` | `settings:read` |
| Read one version | `GET /v1/settings/{version}` | `settings:read` |

A version read on its own carries `version`, `document`, `status`, `created_by`, `created_at`,
`reviewed_by`, `reviewed_at`, `review_comment` and `document_sha256` (the hash recorded in its
audit entries). The listing gives a summary of each version, without its document:
the same fields, plus `enabled_languages`, `default_language` and `report_language`.

Rules:

- One settings version is active at a time. Until one is approved, `GET /v1/settings/active`
  answers `404 not_found`.
- Only a draft can be approved or rejected; anything else answers `409 conflict`. The person who
  created a draft cannot approve it, whatever roles they hold (`403 separation_of_duties`).
- A settings document is never edited, as a draft or after approval. A change is a new version that
  goes through approval.
- Each write appends an audit entry in the same transaction, with entity type `settings` and the
  version number as entity id: `settings.created`, `settings.approved` (with the version it
  supersedes and the comment) and `settings.rejected` (with the comment). Each carries
  `document_sha256`, the SHA-256 of the stored document in canonical JSON, so a document changed
  afterwards no longer matches its audit trail.
- On PostgreSQL, triggers (migration 0003) refuse:
  - inserting a version other than as a draft without a review (migration 0003), so a version
    cannot be written directly as active, superseded or rejected;
  - deleting or truncating settings versions;
  - changing a version's number, author, creation time or document, in any status;
  - any status change other than draft to active, draft to rejected and active to superseded;
  - writing the review (`reviewed_by`, `reviewed_at`, `review_comment`) other than in the move out
    of draft, so a review is never rewritten.

  CHECK constraints (migration 0003) also hold when the triggers are switched off: the status is
  one of the four; a version out of draft has `reviewed_by` and `reviewed_at`; an active or
  superseded version was reviewed by someone other than its author. A rejected version may name its
  author, who can withdraw their own draft.

  As for every such trigger, a role that owns the table can remove them; see `SECURITY.md`.

### Permissions

| Permission | Roles |
|---|---|
| `settings:manage` | `risk_admin` |
| `settings:approve` | `risk_admin` |
| `settings:read` | `verifier`, `rule_author`, `rule_approver`, `risk_admin`, `auditor`, and tokens delegated to an assistant by any of them |

Two administrators are needed for a change: one writes it and another approves it. The
`integrator` role used by connectors cannot read the settings. A delegated token can read them but
never write or approve them, whatever its user's roles.

## The example settings

[`examples/settings/settings-v1.json`](../examples/settings/settings-v1.json) covers the example
policy (channels `green`, `orange`, `red`; control types `none`, `documentary`, `scanner`,
`physical`) in English and French, with English as the default and the report language.

| Control type | Sections | Checklist items |
|---|---|---|
| `none` | none | 0 |
| `documentary` | documents | 6: invoice against declared values, valuation costs, transport document, tariff classification, origin documents, licences |
| `scanner` | documents, seals, scanner result | 4: seal numbers, image against the declared goods, density anomalies, undeclared goods |
| `physical` | documents, seals, physical examination, samples, declarant presence | 8: seals, package count, weight, marks and numbers, goods against their description, origin marking, prohibited or counterfeit goods, new seals |

A physical examination records one of four scopes: full unloading, partial unloading, examination
at the container door, or selected packages opened. The example's
[README](../examples/settings/README.md) says how to load it.
