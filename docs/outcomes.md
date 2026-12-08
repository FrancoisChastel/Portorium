# Outcomes

An outcome records what an inspection found. Portorium 0.2 builds it in steps: first the
vocabulary that findings are written in, the **finding taxonomy**, then inspections and their
signed reports. This document describes the taxonomy. The decision to record outcomes as signed,
append-only revisions is in [ADR 0006](adr/0006-outcomes-as-append-only-revisions.md).

The implementation is in [`src/portorium/outcomes/`](../src/portorium/outcomes/): `taxonomy.py`
and `taxonomy_text.py` (the document and its validation, which are pure), `taxonomy_service.py`
and `taxonomy_api.py` (versions, approval and the API).

## Contents

- [The finding taxonomy](#the-finding-taxonomy)
- [The document](#the-document)
- [Languages](#languages)
- [Fields](#fields)
- [Summary templates](#summary-templates)
- [Correction mappings](#correction-mappings)
- [References](#references)
- [Validation](#validation)
- [Lifecycle of a taxonomy](#lifecycle-of-a-taxonomy)
- [The example taxonomy](#the-example-taxonomy)

## The finding taxonomy

A finding is one thing an inspection established: an undervaluation on line 3, a missing
certificate of origin, goods found that were not declared. The taxonomy lists the kinds of finding
an administration records, grouped into categories, and for each kind:

- the values a finding of that kind records (its **fields**);
- whether it is an **infraction**, which makes the inspection's result an irregularity;
- a default **severity**;
- the kinds it cannot be recorded together with (its **conflicts**);
- the sentence the report uses for it (its **summary**), in every language;
- everyday words an officer can search it by (its **keywords**);
- the corrections to the declaration that propose it (its **correction mappings**).

The taxonomy is data. It is versioned, written by one person and approved by another, like the
decision policy. The core ships no taxonomy: an example aligned on WCO categories lives under
[`examples/taxonomy/`](../examples/taxonomy/), because a list of findings is an administration's
own practice (design rule 7).

## The document

A small but complete example: one category, one finding type, two languages.

```json
{
  "languages": ["en", "fr"],
  "categories": [
    {
      "code": "VAL",
      "label": {"en": "Valuation", "fr": "Valeur en douane"},
      "description": {"en": "Findings on the declared customs value.", "fr": "Constatations relatives à la valeur en douane déclarée."}
    }
  ],
  "types": [
    {
      "code": "VAL.001",
      "category": "VAL",
      "label": {"en": "Undervaluation", "fr": "Sous-évaluation"},
      "description": {"en": "The declared value is below the value found.", "fr": "La valeur déclarée est inférieure à la valeur constatée."},
      "infraction": true,
      "severity": "high",
      "fields": [
        {"name": "line_no", "type": "line", "required": true, "label": {"en": "Line", "fr": "Article"}},
        {"name": "declared_value", "type": "amount", "required": true, "label": {"en": "Declared value", "fr": "Valeur déclarée"}},
        {"name": "found_value", "type": "amount", "required": true, "label": {"en": "Value found", "fr": "Valeur constatée"}},
        {"name": "comment", "type": "text", "required": false, "label": {"en": "Comment", "fr": "Commentaire"}}
      ],
      "conflicts": [],
      "summary": {
        "en": "Line {line_no}: {declared_value} declared, {found_value} found",
        "fr": "Article {line_no} : valeur déclarée {declared_value}, valeur constatée {found_value}"
      },
      "keywords": {"en": ["undervaluation", "low price"], "fr": ["sous-évaluation", "minoration de valeur"]},
      "correctable_from": [
        {
          "field": "line.customs_value",
          "direction": "increase",
          "prefill": {"line_no": "$line_no", "declared_value": "$declared", "found_value": "$found"}
        }
      ],
      "wco_ref": {"text": "WTO Valuation Agreement, Article 1", "verified": false}
    }
  ]
}
```

| Key | Meaning |
|---|---|
| `languages` | Two-letter language codes. Every text exists in each of them. The first is the default. |
| `categories[].code` | Two to five capital letters, for example `VAL`. |
| `categories[].label`, `description` | Localized text. |
| `types[].code` | The category code, a dot and three digits, for example `VAL.001`. |
| `types[].category` | The code of an existing category, equal to the code's prefix. |
| `types[].label`, `description` | Localized text. |
| `types[].infraction` | `true` when a finding of this type is an irregularity. Compliant findings and behavioural observations are `false`. |
| `types[].severity` | `none`, `low`, `medium` or `high`. The default for a new finding. |
| `types[].fields` | The values a finding records. See [Fields](#fields). Default: none. |
| `types[].conflicts` | Codes of types that cannot be recorded on the same inspection. Default: none. |
| `types[].summary` | Localized report wording. See [Summary templates](#summary-templates). |
| `types[].keywords` | Search words per language. A language may have none. Default: none. |
| `types[].correctable_from` | The corrections that propose this type. See [Correction mappings](#correction-mappings). Default: none. |
| `types[].wco_ref` | Optional. See [References](#references). |

Unknown keys are refused everywhere in the document.

## Languages

Every text a person reads is a map from language code to text: category labels and descriptions,
type labels, descriptions and summaries, field labels and hints, and enum option labels. Each map
must have exactly one entry for every language in `languages`, no more and no less. Adding a
language to a taxonomy therefore means translating all of it in the same version.

Keywords are the exception: a type may have keywords in some languages and not in others, but only
in declared languages.

Inspection reports, which come in a later step of 0.2, are generated in the officer's language
from these texts. Their data form uses codes (type codes, field names, option values), so a report
can be shown in any language the taxonomy has.

## Fields

| Key | Meaning |
|---|---|
| `name` | A lower-case identifier, `^[a-z][a-z0-9_]{0,40}$`, unique within the type |
| `type` | One of the types below |
| `required` | Whether a finding of this type needs the value |
| `label` | Localized text |
| `hint` | Optional localized help text |
| `options` | For `enum` fields only, and required for them: a non-empty list of `{"value", "label"}`. A value is a code such as `x-ray` or `invoice`, unique within the field; the label is localized text. |

| Type | Holds |
|---|---|
| `string` | A short text: an identifier, a code, a name |
| `text` | A longer text: a description, evidence, a comment |
| `number` | A quantity, a count or a measurement |
| `amount` | A sum of money in the declaration's currency. The taxonomy never fixes a currency. |
| `enum` | One of the field's `options` |
| `date` | A calendar date |
| `line` | The number of a line of the declaration |

## Summary templates

`summary` is the sentence the report prints for a finding, per language. It names the finding's
values in braces: `{declared_value}`. A placeholder must be one of the type's field names or
`{line_no}`, which is always available and stands for the line the finding is about. A brace that
opens or closes nothing is refused, so a template never prints a stray `{`.

## Correction mappings

During an inspection an officer corrects the declaration as they go: a line's value, its HS code,
its origin; a line found that was not declared. The correction mappings are what lets such a
correction propose the proper finding: the types whose `correctable_from` matches the corrected
path and the direction of the change, with their fields pre-filled. Inspections themselves come in
a later step of 0.2. The mappings are the administration's data, not code.

| Key | Meaning |
|---|---|
| `field` | The corrected path, from the list below |
| `direction` | `increase`, `decrease` or `any`. `increase` and `decrease` are allowed on numeric paths only. |
| `prefill` | Which of the type's fields the correction fills in: `$declared` (the declared value), `$found` (the value found) or `$line_no` (the corrected line's number). Every key must be one of the type's fields. Default: nothing. |

| Path | Numeric |
|---|---|
| `line.customs_value` | yes |
| `line.quantity` | yes |
| `line.gross_weight_kg` | yes |
| `line.hs_code`, `line.origin_country`, `line.unit`, `line.description` | no |
| `line.added` (a line found but not declared), `line.removed` | no |
| `declaration.fob_value`, `declaration.cif_value` | yes |
| `declaration.origin_country`, `declaration.regime_code`, `declaration.importer`, `declaration.exporter`, `declaration.declarant` | no |

The paths name fields of the [canonical declaration](../src/portorium/declarations/models.py).
Pre-filled values are only ever taken from the correction itself; a mapping cannot fill a field
with a fixed sentence.

## References

`wco_ref` points to where a finding type comes from: a WCO instrument, a WTO agreement or another
convention. It is `{"text": "...", "verified": false}`. `verified` stays `false` until a customs
expert has checked the reference, and a reference that is not verified should be presented as one
to verify.

## Validation

A document is refused, with a message that says where, when:

- a code, a field name, an option value or a language code does not have its expected form;
- two languages, two categories, two types, two fields of a type or two options of a field share a
  code or a name;
- a type's category does not exist, or its code does not start with its category;
- a type conflicts with itself or with a type that does not exist;
- a summary names a placeholder that is not a field of the type or `line_no`, or has an unmatched
  brace;
- a prefill names a field the type does not have;
- `increase` or `decrease` is used on a path that is not numeric;
- an `enum` field has no options, or a field of another type has options;
- a localized text misses a declared language or has text in an undeclared one;
- keywords use an undeclared language;
- a limit is exceeded.

Problems found across the whole document are reported together, up to 20 at a time.

| Limit | Value |
|---|---|
| Languages | 16 |
| Categories | 32 |
| Finding types | 500 |
| Fields per type | 40 |
| Options per field | 100 |
| Correction mappings per type | 16 |
| Keywords per type and language | 20, each at most 64 characters |
| Label | 200 characters |
| Description and hint | 2,000 characters |
| Summary | 500 characters |
| Reference text | 500 characters |

The whole request must also fit within `PORTORIUM_MAX_REQUEST_BYTES` (1,000,000 bytes by default).
The example taxonomy is about 145 kB.

## Lifecycle of a taxonomy

A taxonomy version has one of four statuses: `draft`, `active`, `superseded` or `rejected`. It
follows the decision policy's lifecycle.

| Step | Route | Who |
|---|---|---|
| Create a draft | `POST /v1/taxonomies` | `taxonomy:write` |
| Approve: the draft becomes active and the previous active version becomes superseded | `POST /v1/taxonomies/{version}/approve`, with an optional comment | `taxonomy:approve`, and **not the person who created the draft** |
| Reject, with a comment | `POST /v1/taxonomies/{version}/reject` | `taxonomy:approve` |
| Read | `GET /v1/taxonomies` (paged with `limit` and `offset`, newest first), `GET /v1/taxonomies/active`, `GET /v1/taxonomies/{version}` | `outcomes:read` |

Rules:

- One taxonomy version is active at a time. Until one is approved, `GET /v1/taxonomies/active`
  answers `404 not_found`.
- Only a draft can be approved or rejected; anything else answers `409 conflict`. The person who
  created a draft cannot approve it, whatever roles they hold (`403 separation_of_duties`).
- An approved taxonomy is never edited. A change is a new version that goes through approval.
- Each write appends an audit entry in the same transaction, with entity type `taxonomy` and the
  version number as entity id: `taxonomy.created`, `taxonomy.approved` (with the version it
  supersedes and the comment) and `taxonomy.rejected` (with the comment). Each carries
  `document_sha256`, the SHA-256 of the stored document in canonical JSON, so a document changed
  afterwards no longer matches its audit trail.
- On PostgreSQL, triggers refuse to delete or truncate taxonomy versions, to change the version
  number or the author, to change the document once the version has left draft, and to put a
  version back into draft. As for every such trigger, a role that owns the table can remove them;
  see `SECURITY.md`.

### Permissions

| Permission | Roles |
|---|---|
| `taxonomy:write` | `risk_admin` |
| `taxonomy:approve` | `risk_admin` |
| `outcomes:read` | `verifier`, `rule_author`, `rule_approver`, `risk_admin`, `auditor`, and tokens delegated to an assistant by any of them |

The `integrator` role used by connectors cannot read the taxonomy.

## The example taxonomy

[`examples/taxonomy/findings-v1.json`](../examples/taxonomy/findings-v1.json) is a complete
taxonomy, in English and French, converted from the findings list of the prototype this project grew
out of: 10 categories and 69 finding types.

| Code | Category | Types |
|---|---|---|
| `COMP` | Compliant | 3 |
| `VAL` | Valuation | 10 |
| `CLA` | Classification | 6 |
| `ORG` | Origin | 6 |
| `QTY` | Quantity | 6 |
| `PRO` | Prohibitions | 10 |
| `IPR` | Intellectual property | 6 |
| `SEC` | Security | 7 |
| `PRC` | Procedural | 8 |
| `BEH` | Behavioural (not infractions) | 7 |

Its correction mappings propose: an undervaluation (`VAL.001`) when a line's value is raised and an
overvaluation (`VAL.002`) when it is lowered; a classification finding (`CLA.001` to `CLA.003`) when
an HS code changes; a false origin (`ORG.001`) when a line's origin changes; a shortfall or an
excess (`QTY.001`, `QTY.002`) when a quantity goes down or up; undeclared goods (`QTY.003`) when a
line is added; a description or unit finding (`QTY.004`, `QTY.005`); and a wrong regime
(`PRC.006`) when the declaration's regime changes.

Amounts carry no currency of their own, and no reference has been verified. The example's
[README](../examples/taxonomy/README.md) says how to load it.
