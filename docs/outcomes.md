# Outcomes

An outcome records what an inspection found. Portorium 0.2 builds it in steps: first the
vocabulary that findings are written in, the **finding taxonomy**, then inspections and their
signed reports. This document describes the taxonomy. The decision to record outcomes as signed,
append-only revisions is in [ADR 0006](adr/0006-outcomes-as-append-only-revisions.md).

The implementation is in [`src/portorium/outcomes/`](../src/portorium/outcomes/): `taxonomy.py`,
`taxonomy_checks.py` and `taxonomy_text.py` (the document and its validation, which are pure),
`taxonomy_service.py` and `taxonomy_api.py` (versions, approval and the API). The checks on
localized text and the way problems are reported are shared with the deployment settings, in
[`localized.py`](../src/portorium/localized.py) and [`problems.py`](../src/portorium/problems.py).

## Contents

- [The finding taxonomy](#the-finding-taxonomy)
- [The document](#the-document)
- [Languages](#languages)
- [Fields](#fields)
- [Line-level types](#line-level-types)
- [Conflicts](#conflicts)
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
| `languages` | BCP 47 language tags in their common shape and canonical case, in ASCII: a language of two or three lower-case letters, an optional script of four letters with a capital first (`Hant`), and an optional region of two capitals or three digits (`en`, `ast`, `fr-CH`, `zh-Hant`, `es-419`, `sr-Latn-RS`). Other subtags (variants, extensions, private use) are not accepted. Every text exists in each of them. The first is the default. |
| `categories[].code` | Two to five capital letters, for example `VAL`. |
| `categories[].label`, `description` | Localized text. |
| `types[].code` | The category code, a dot and three ASCII digits, for example `VAL.001`. |
| `types[].category` | The code of an existing category, equal to the code's prefix. |
| `types[].label`, `description` | Localized text. |
| `types[].infraction` | `true` when a finding of this type is an irregularity. Compliant findings and behavioural observations are `false`. |
| `types[].severity` | `none`, `low`, `medium` or `high`. The default for a new finding. |
| `types[].fields` | The values a finding records. See [Fields](#fields). Default: none. |
| `types[].conflicts` | Codes of types that cannot be recorded together with this one. See [Conflicts](#conflicts). Default: none. |
| `types[].summary` | Localized report wording. See [Summary templates](#summary-templates). |
| `types[].keywords` | Search words per language. A language may have none. Default: none. |
| `types[].correctable_from` | The corrections that propose this type. See [Correction mappings](#correction-mappings). Default: none. |
| `types[].wco_ref` | Optional. See [References](#references). |

Unknown keys are refused everywhere in the document.

## Languages

Every text a person reads is a map from language tag to text: category labels and descriptions,
type labels, descriptions and summaries, field labels and hints, and enum option labels. Each map
must have exactly one entry for every language in `languages`, no more and no less. Adding a
language to a taxonomy therefore means translating all of it in the same version.

Keywords are the exception: a type may have keywords in some languages and not in others, but only
in declared languages.

These texts end up in signed reports, so they may not contain characters that hide, reorder or
break what a reader sees: NUL and the other C0 control characters, DEL, the C1 control characters
(NEL, U+0085, among them), the Unicode bidirectional marks (U+061C, U+200E, U+200F, U+202A to
U+202E, U+2066 to U+2069), and the line and paragraph separators (U+2028, U+2029). The one
exception is that descriptions and hints may contain tabs and line feeds. A text made only of
invisible characters counts as empty and is refused: zero-width characters (U+200B to U+200D,
U+2060, U+FEFF), the soft hyphen (U+00AD), tag characters (U+E0000 to U+E007F) and variation
selectors (U+FE00 to U+FE0F, U+E0100 to U+E01EF), alone or with white space. Within visible text
they are kept. The same applies to keywords and to the text of a reference.

Signed inspection reports record codes (type codes, field names, option values), not words, and
are rendered from these texts: in the official report language of the deployment settings, or as
a courtesy translation in another language they enable ([reports.md](reports.md#rendering)).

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
| `line` | The number of a line of the declaration. Only the field named `line_no` may have this type. |

## Line-level types

A finding is about the whole declaration, or about one of its lines. A type is **line-level** when
it has a field of type `line`. There is one source for the line:

- a `line` field must be named `line_no`, and a field named `line_no` must be of type `line`;
- a type has at most one `line` field.

Whether `line_no` is required is the type's choice. The example makes it optional where a finding
can concern the whole declaration as well as one line, such as a false origin.

## Conflicts

`conflicts` lists the types that cannot be recorded together with this one, such as a shortage and
an excess of the same goods.

- **Between two line-level types, a conflict applies per line.** A shortage on line 1 and an excess
  on line 3 is ordinary; a shortage and an excess on the same line is not. When either finding has
  no line, the conflict applies to the whole inspection.
- **Otherwise it applies per inspection.**
- **A conflict holds both ways, and both types must list it.** A document where `QTY.001` lists
  `QTY.002` but `QTY.002` does not list `QTY.001` is refused, rather than completed silently.
- A type cannot conflict with itself, and cannot list the same conflict twice.

An inspection reports conflicting findings as a problem that blocks signing; see
[inspections.md](inspections.md#problems-and-blockers).

## Summary templates

`summary` is the sentence the report prints for a finding, per language. It names the finding's
values in braces: `{declared_value}`. A placeholder must be one of the type's field names, so
`{line_no}` can only appear on a line-level type. A brace that opens or closes nothing is refused,
so a template never prints a stray `{`.

## Correction mappings

During an inspection an officer corrects the declaration as they go: a line's value, its HS code,
its origin; a line found that was not declared. The correction mappings are what lets such a
correction propose the proper finding: the types whose `correctable_from` matches the corrected
path and the direction of the change, with their fields pre-filled (see
[inspections.md](inspections.md#corrections)). The mappings are the administration's data, not
code.

| Key | Meaning |
|---|---|
| `field` | The corrected path, from the list below |
| `direction` | `increase`, `decrease` or `any`. `increase` and `decrease` are allowed on numeric paths only. |
| `prefill` | Which of the type's fields the correction fills in, and from what: `$declared` (the declared value), `$found` (the value found) or `$line_no` (the corrected line's number). Every key must be one of the type's fields. Default: nothing. |

| Path | Kind of value |
|---|---|
| `line.customs_value`, `line.quantity`, `line.gross_weight_kg` | Numeric |
| `declaration.fob_value`, `declaration.cif_value` | Numeric |
| `line.hs_code`, `line.origin_country`, `line.unit`, `line.description` | Text |
| `declaration.origin_country`, `declaration.regime_code`, `declaration.importer`, `declaration.exporter`, `declaration.declarant` | Text |
| `line.added` (a line found but not declared), `line.removed` (a line declared but not found) | None: only the line number |

The paths name fields of the [canonical declaration](../src/portorium/declarations/models.py); a
test derives them from it, so a new field of the declaration cannot be forgotten silently.

What a correction may pre-fill:

| Source | Allowed on | Fills |
|---|---|---|
| `$line_no` | `line.*` paths only | The `line_no` field only |
| `$declared`, `$found` on a numeric path | Numeric paths | A `number` or `amount` field |
| `$declared`, `$found` on a text path | Text paths | A `string` or `text` field |
| `$declared`, `$found` | Never on `line.added` or `line.removed` | Nothing |

- **A correction on a line proposes a line-level type and fills its line.** Every mapping on a
  `line.*` path must have `"line_no": "$line_no"` in its `prefill`.
- **An `enum` field is never pre-filled.** A declared value is free text in the declaration and
  need not be one of the field's options; the officer picks the option.
- Pre-filled values are only ever taken from the correction itself; a mapping cannot fill a field
  with a fixed sentence.

## References

`wco_ref` points to where a finding type comes from: a WCO instrument, a WTO agreement or another
convention. It is `{"text": "...", "verified": false}`. `verified` stays `false` until a customs
expert has checked the reference, and a reference that is not verified should be presented as one
to verify.

## Validation

A document is refused, with a message that says where, when:

- a code, a field name, an option value or a language tag does not have its expected form (type
  codes take ASCII digits only, so `VAL.٠٠١` is refused);
- two languages, two categories, two types, two fields of a type or two options of a field share a
  code or a name;
- a type's category does not exist, or its code does not start with its category;
- a type conflicts with itself, lists a conflict twice, conflicts with a type that does not exist,
  or conflicts with a type that does not list it back;
- a `line` field is not named `line_no`, a field named `line_no` is not of type `line`, or a type
  has more than one `line` field;
- a summary names a placeholder that is not a field of the type, or has an unmatched brace;
- a prefill names a field the type does not have, or breaks a rule of
  [Correction mappings](#correction-mappings);
- `increase` or `decrease` is used on a path that is not numeric;
- an `enum` field has no options, or a field of another type has options;
- a localized text misses a declared language or has text in an undeclared one;
- keywords use an undeclared language;
- a text contains a control or bidirectional character or a line or paragraph separator, or has
  only invisible characters (see [Languages](#languages));
- a limit is exceeded.

The checks of a type and of the whole document are reported together, so a long document is not
fixed one error per attempt. **The list is truncated after 20 problems**, with a count of the
ones not shown, so fixing those 20 can reveal more. Errors in the form of a value (a pattern, a
missing key, a wrong type, a length) are reported first, on their own, by where they are.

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
The example taxonomy is about 150 kB.

## Lifecycle of a taxonomy

A taxonomy version has one of four statuses: `draft`, `active`, `superseded` or `rejected`. It
follows the decision policy's lifecycle.

| Step | Route | Who |
|---|---|---|
| Create a draft | `POST /v1/taxonomies` | `taxonomy:write` |
| Approve: the draft becomes active and the previous active version becomes superseded | `POST /v1/taxonomies/{version}/approve`, with an optional comment | `taxonomy:approve`, and **not the person who created the draft** |
| Reject, with a comment | `POST /v1/taxonomies/{version}/reject` | `taxonomy:approve` |
| List the versions, newest first, paged with `limit` and `offset` | `GET /v1/taxonomies` | `outcomes:read` |
| Read one version with its document and its `document_sha256` | `GET /v1/taxonomies/active`, `GET /v1/taxonomies/{version}` | `outcomes:read` |

The listing gives a summary of each version, not its document: `version`, `status`, `created_by`,
`created_at`, `reviewed_by`, `reviewed_at`, `review_comment`, `document_sha256` (the hash recorded
in its audit entries), `category_count` and `type_count`.

Rules:

- One taxonomy version is active at a time. Until one is approved, `GET /v1/taxonomies/active`
  answers `404 not_found`.
- Only a draft can be approved or rejected; anything else answers `409 conflict`. The person who
  created a draft cannot approve it, whatever roles they hold (`403 separation_of_duties`).
- A taxonomy document is never edited, as a draft or after approval. A change is a new version
  that goes through approval.
- Each write appends an audit entry in the same transaction, with entity type `taxonomy` and the
  version number as entity id: `taxonomy.created`, `taxonomy.approved` (with the version it
  supersedes and the comment) and `taxonomy.rejected` (with the comment). Each carries
  `document_sha256`, the SHA-256 of the stored document in canonical JSON, so a document changed
  afterwards no longer matches its audit trail.
- On PostgreSQL, triggers refuse:
  - inserting a version other than as a draft without a review (migration 0003), so a version
    cannot be written directly as active, superseded or rejected;
  - deleting or truncating taxonomy versions;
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

Twelve types are line-level: `VAL.001`, `VAL.002`, `CLA.001` to `CLA.004`, `ORG.001` and `QTY.001`
to `QTY.005`. For `ORG.001` and `QTY.003` the line is optional.

Its correction mappings propose: an undervaluation (`VAL.001`) when a line's value is raised and an
overvaluation (`VAL.002`) when it is lowered; a classification finding (`CLA.001` to `CLA.003`) when
an HS code changes; a false origin (`ORG.001`) when the origin of a line or of the declaration
changes; a shortfall or an excess (`QTY.001`, `QTY.002`) when a quantity goes down or up;
undeclared goods (`QTY.003`) when a line is added; a description or unit finding (`QTY.004`,
`QTY.005`); and a wrong regime (`PRC.006`) when the declaration's regime changes. Every mapping on a
line fills `line_no`.

The basis of a valuation estimate (`VAL.001`, `VAL.002`) and the method used instead of the
transaction value (`VAL.006`) are chosen from the methods of the WTO Valuation Agreement:
transaction value (Article 1, for example from another invoice found), identical goods (Article 2),
similar goods (Article 3), deductive value (Article 5), computed value (Article 6) and the fallback
method (Article 7).

Its search words are the words officers write ("too cheap", "hidden goods", "unsigned", "ne
concordent pas", drug and weapon names), which the text-to-finding plugin's heuristic searches by;
no type is searched by a generic word such as "documents", "other" or "hidden" on its own.

Amounts carry no currency of their own, and no reference has been verified. The example's
[README](../examples/taxonomy/README.md) says how to load it.
