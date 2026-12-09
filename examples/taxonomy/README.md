# Example finding taxonomy

[`findings-v1.json`](findings-v1.json) is a complete finding taxonomy in English and French: 10
categories and 69 finding types, aligned on WCO categories. It is the findings list of the prototype
this project grew out of, converted to Portorium's format. The format, its validation and the
lifecycle of a taxonomy are described in [`docs/outcomes.md`](../../docs/outcomes.md).

**It is an example, not a standard.** Portorium ships no taxonomy of its own: each administration
records findings in its own terms. Start from this file, adapt it, and have it approved like any
other taxonomy version.

## What it contains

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
| `BEH` | Behavioural (observations, not infractions) | 7 |

For each type: its label and description, whether it is an infraction, its default severity, its
required and optional fields, the types it conflicts with, its summary template, a few search
keywords per language, and the corrections that propose it.

What changed from the prototype:

- **Every text exists in English and French.** The French uses customs vocabulary: sous-évaluation,
  classement tarifaire, origine, marchandises non déclarées, contrefaçon, pièces justificatives.
- **No currency is fixed.** An amount is in the declaration's currency, so the prototype's currency
  fields and its "(USD)" labels are gone. The one exception is undeclared cash (`SEC.005`), where
  the currency of the cash found is a plain text field.
- **Corrections pre-fill only from the correction itself**: the declared value, the value found and
  the line number. The prototype's canned "basis of estimate" sentence is gone.
- **Twelve types record the line they are about** in a `line_no` field: `VAL.001`, `VAL.002`,
  `CLA.001` to `CLA.004`, `ORG.001` and `QTY.001` to `QTY.005`. Every correction on a line fills
  it, and their summaries name it. For `ORG.001` and `QTY.003` the line is optional.
- **A line found but not declared proposes undeclared goods** (`QTY.003`), which the prototype could
  not do, and a false origin (`ORG.001`) is also proposed when the declaration's own origin is
  corrected.
- **A valuation estimate names its method.** The basis of an estimate (`VAL.001`, `VAL.002`) and
  the method used instead of the transaction value (`VAL.006`) are chosen from the methods of the
  WTO Valuation Agreement, from the transaction value (Article 1) to the fallback method
  (Article 7). Descriptions no longer refer to a "market price", which is not a basis of customs
  value.
- **Yes/no questions are choices**, such as whether a genuine invoice was obtained (`VAL.007`).
- **Fields that a correction fills are never lists of options.** The declared and correct units of
  `QTY.005` are text, since a declaration's unit need not be one of a fixed list.
- **Keywords were written for this file** from each type's label and description, then
  extended with the words officers actually write, in English and French: "undervalued", "too
  cheap", "overvalued", "inflated", "proforma", "misclassified", "wrong tariff", "wrong origin",
  "transshipment", "shortage", "fewer than declared", "extra units", "hidden goods", "concealed",
  "goods not declared", "smuggled", "compartment", "knock-off", "pirated", drug and weapon names,
  "antique", "artefact", "inconsistent", "do not match" ("ne concordent pas"), "unsigned"
  ("non signé")... Words that say nothing of a finding on their own and drew unrelated
  sentences to a type ("documents" alone, "other", "autre", "hidden", "not declared", "trop bas",
  "manque") were removed or replaced with phrases tied to the finding ("hidden goods", "goods not
  declared", "prix trop bas", "colis manquants"). These are the words the text-to-finding
  plugin's heuristic searches by.

## The references are unverified

Each type carries a `wco_ref`, the reference the prototype gave it. These references mix WCO
instruments, WTO agreements, other conventions and a few generic placeholders such as "Relevant
national legislation", and their chapter and article numbers have not been checked. Every one is
therefore marked `"verified": false`. Have a customs expert check them, correct them and set
`verified` to `true` in your own version before relying on them.

## Load it

A taxonomy is written by one `risk_admin` and approved by another. With the evaluation stack
running (`make up`, which uses development sign-in), from this directory:

```bash
export CORE=http://localhost:8000
WRITER=$(docker compose exec -T api portorium dev-token --sub admin-a --roles risk_admin)
APPROVER=$(docker compose exec -T api portorium dev-token --sub admin-b --roles risk_admin)

# Create a draft. The answer carries its version number.
curl -X POST "$CORE/v1/taxonomies" -H "Authorization: Bearer $WRITER" \
     -H "Content-Type: application/json" --data @findings-v1.json

# Approve it as someone else (replace 1 with the version returned above).
curl -X POST "$CORE/v1/taxonomies/1/approve" -H "Authorization: Bearer $APPROVER" \
     -H "Content-Type: application/json" --data '{"comment": "example taxonomy"}'

curl "$CORE/v1/taxonomies/active" -H "Authorization: Bearer $APPROVER"
```

In production, the tokens come from the administration's identity provider instead.

Changing a search word changes the document, so loading this file where an earlier copy is in
force makes a new findings-list version, with its own `document_sha256`.

The file is checked in the core's tests: it must validate, have its 10 categories and 69 types, be
complete in French, keep its correction mappings and its everyday search words, and have no single
generic search word
([`tests/unit/test_example_taxonomy.py`](../../tests/unit/test_example_taxonomy.py)). It is also
loaded and approved through the API
([`tests/api/test_taxonomies.py`](../../tests/api/test_taxonomies.py)).
