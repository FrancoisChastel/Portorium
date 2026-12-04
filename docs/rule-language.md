# Rule language

A rule's condition is an **expression**: a tree of JSON nodes that compares values taken from one
declaration. The expression is plain data, so it can be stored, compared between versions and
reviewed before it is approved.

This document is the reference for the expression language in Portorium 0.1. The implementation is
in [`src/portorium/rules/`](../src/portorium/rules/) (`expression.py`, `features.py`,
`evaluator.py`), and the semantics below are pinned by `tests/unit/test_evaluator.py`.

An expression only says *when* a rule fires. What the rule recommends when it fires (a channel and a
control type) is set on the rule itself; how recommendations are combined into a decision is
described in [decision-policy.md](decision-policy.md).

## Contents

- [Node types](#node-types)
- [Values](#values)
- [Operators](#operators)
- [Matching semantics](#matching-semantics)
- [Limits and validation](#limits-and-validation)
- [Feature catalogue](#feature-catalogue)
- [Triggers](#triggers)
- [Worked examples](#worked-examples)

## Node types

Every node is a JSON object with a `type`. There are five types. A node with a key that its type
does not define is rejected.

A node does not simply match or not: it can also be *unknown*, when the data needed to evaluate it
is absent. [True, false and unknown](#true-false-and-unknown) explains how that propagates.

| `type` | Fields | Matches (is true) when |
|---|---|---|
| `comparison` | `field`, `op`, `value` | the feature named by `field` satisfies `op` against `value` |
| `all_of` | `children`, optional `label` | every child matches |
| `any_of` | `children`, optional `label` | at least one child matches |
| `not` | `child` | the child is false |
| `rule_ref` | `rule_id`, optional `negated` | the referenced rule fires (or its condition is false, when `negated`) |

### `comparison`

Compares one feature of the declaration with a constant.

```json
{ "type": "comparison", "field": "derived.value_per_kg", "op": "less_than", "value": 25 }
```

- `field`: a path from the [feature catalogue](#feature-catalogue), 1 to 128 characters.
- `op`: one of the [operators](#operators).
- `value`: a single value or a list, depending on the operator. See [Values](#values).

### `all_of`

Matches when every child matches.

```json
{
  "type": "all_of",
  "label": "New importer, footwear",
  "children": [
    { "type": "comparison", "field": "hs.chapter", "op": "equals", "value": "64" },
    { "type": "comparison", "field": "importer.age_months", "op": "less_than", "value": 12 }
  ]
}
```

- `children`: one or more nodes. An empty list is rejected.
- `label`: optional text of up to 120 characters for the people who read the rule. It has no effect
  on evaluation.

### `any_of`

Matches when at least one child matches. Same fields as `all_of`.

```json
{
  "type": "any_of",
  "children": [
    { "type": "comparison", "field": "origin.country", "op": "in", "value": ["AA", "BB"] },
    { "type": "comparison", "field": "lines.origin_countries", "op": "in", "value": ["AA", "BB"] }
  ]
}
```

### `not`

Matches when its single child is false.

```json
{
  "type": "not",
  "child": { "type": "comparison", "field": "declaration.flow", "op": "equals", "value": "transit" }
}
```

A `not` whose child is unknown is itself unknown: negation never turns missing data into a match.
See [True, false and unknown](#true-false-and-unknown).

### `rule_ref`

Reuses another rule's condition. It matches when the rule identified by `rule_id` fires on the same
declaration. With `negated` set to `true`, it matches when that rule's condition is false.

```json
{ "type": "rule_ref", "rule_id": "R-0A1B2C3D4E", "negated": false }
```

- `rule_id`: the identifier of another rule, 1 to 64 characters.
- `negated`: optional, `false` by default.

If the referenced rule cannot be evaluated, the reference is unknown, negated or not. See
[Rule references](#rule-references).

## Values

A `value` is a string, a number, or a list of strings and numbers.

- Types are strict. `"10000"` is a string and `10000` is a number; neither is converted to the
  other.
- A numeric feature is compared with numbers. A text or list feature is compared with strings. This
  applies to every item of a list given to `in` or `not_in`.
- `in` and `not_in` take a non-empty list. Every other operator takes a single value.
- The parser also accepts `true` and `false`, but no feature is boolean, so validation rejects a
  boolean value on every feature.

Validation enforces these rules when a rule is saved; see
[Limits and validation](#limits-and-validation).

## Operators

Features have one of three types: `number`, `string` or `string_list`. An operator applies to some
types only.

| Operator | `number` | `string` | `string_list` | Value |
|---|:---:|:---:|:---:|---|
| `equals` | yes | yes | no | single |
| `not_equals` | yes | yes | no | single |
| `less_than` | yes | no | no | single |
| `less_than_or_equals` | yes | no | no | single |
| `greater_than` | yes | no | no | single |
| `greater_than_or_equals` | yes | no | no | single |
| `in` | yes | yes | yes | list |
| `not_in` | yes | yes | yes | list |
| `contains` | no | yes | yes | single |
| `starts_with` | no | yes | yes | single |

## Matching semantics

### True, false and unknown

Evaluation uses three values. A node is **true**, **false** or **unknown**.

A comparison is **unknown** when it cannot be evaluated:

- the feature's value is missing from the declaration (see [Missing values](#missing-values));
- `field` is not in the catalogue;
- the operator does not apply to the feature's type;
- the value has the wrong type for the feature or the operator.

A `rule_ref` is unknown when the rule it points to cannot be evaluated (see
[Rule references](#rule-references)).

Unknown propagates through the other nodes:

| Node | True when | False when | Unknown when |
|---|---|---|---|
| `not` | the child is false | the child is true | the child is unknown |
| `all_of` | every child is true | any child is false | no child is false and at least one is unknown |
| `any_of` | any child is true | every child is false | no child is true and at least one is unknown |

**A rule fires only when its expression is true.** Unknown is not true, so a rule never fires
because data was absent, and a `not` cannot turn absent data into a match.

A definite answer is never hidden by an unknown one. With `U` unknown, `T` true and `F` false:

| Expression | Result | Why |
|---|---|---|
| `any_of [U, T]` | true | one child is true, whatever the other would have been |
| `any_of [U, F]` | unknown | the unknown child could have decided it |
| `all_of [U, T]` | unknown | the unknown child could have decided it |
| `all_of [U, F]` | false | one child is false, whatever the other would have been |
| `not U` | unknown | |
| `not (all_of [U, F])` | true | the group is false for certain |

The tables below say when a comparison is true. Whenever the value is present and the comparison
is well-formed, it is otherwise false.

### Numbers

Every numeric feature is a floating-point number, and the value is converted to one before the
comparison. `equals 10000` is true for a customs value of `10000.00`.

| Operator | True when |
|---|---|
| `equals`, `not_equals` | the feature is, or is not, exactly equal to the value |
| `less_than`, `less_than_or_equals`, `greater_than`, `greater_than_or_equals` | the usual ordering holds |
| `in` | the feature is equal to one of the listed numbers |
| `not_in` | the feature is equal to none of the listed numbers |

Equality is exact. For a ratio such as `derived.value_per_kg`, use the ordering operators.

### Text

Text comparisons ignore case. `"nbo"`, `"NBO"` and `"Nbo"` are the same value.

| Operator | True when |
|---|---|
| `equals` | the feature and the value are the same text |
| `not_equals` | they are different |
| `in` | the feature is the same text as one of the listed values |
| `not_in` | the feature is the same text as none of them |
| `contains` | the value appears anywhere in the feature (substring) |
| `starts_with` | the feature begins with the value |

### Lists

A `string_list` feature holds one value per distinct line attribute, for example the HS chapters of
all lines. Matching ignores case, as for text.

| Operator | True when |
|---|---|
| `in` | **any** element is one of the listed values |
| `not_in` | **no** element is one of the listed values |
| `contains` | one element is **exactly** the value (membership, not substring) |
| `starts_with` | **any** element begins with the value |

`contains` on a list is exact membership. With lines in chapter 64 only:

- `lines.hs_chapters contains "64"` is true;
- `lines.hs_chapters contains "6"` is false.

To match a prefix, use `starts_with`: `lines.hs_codes starts_with "6403"` is true for a declaration
with a line classified `64039900`.

Each list feature is evaluated on its own. Two list comparisons in an `all_of` do not have to be
satisfied by the same line: `lines.hs_chapters contains "61"` together with
`lines.origin_countries in ["AA"]` is true for a declaration where one line is in chapter 61 and a
different line originates from `AA`.

### Missing values

A feature is **missing** when the data it needs is absent from the declaration: no CIF value, no
declarant, an importer with no registration date. A list feature with no elements is missing too:
`lines.origin_countries` is missing when no line declares an origin. The
[catalogue](#feature-catalogue) says when each feature can be missing.

A comparison on a missing value is unknown, whatever the operator. This includes the negative
operators: `derived.cif_to_fob_ratio not_equals 5` is unknown for a declaration without a CIF
value, and `lines.origin_countries not_in ["AA"]` is unknown when no line declares an origin.

Wrapping the comparison in `not` does not change that. For a rule made of the single expression
shown:

| Expression | Origin is `AA` | Origin is `ZZ` | Origin is missing |
|---|:---:|:---:|:---:|
| `origin.country equals "AA"` | fires | does not fire | does not fire |
| `origin.country not_equals "AA"` | does not fire | fires | does not fire |
| `not (origin.country equals "AA")` | does not fire | fires | does not fire |

No operator tests whether a value is absent. A rule that should also cover declarations where a
value is missing needs another condition that is true for them, combined with `any_of`.

### Unknown features, operators and value types

A comparison is unknown, and validation reports an issue, when:

- `field` is not in the catalogue;
- the operator does not apply to the feature's type (`declaration.office greater_than 3`);
- a numeric feature is compared with a string (`declaration.customs_value equals "10000"`);
- a text or list feature is compared with a number (`declaration.office equals 5`), including
  inside a list (`declaration.office in [5]`);
- `in` or `not_in` is given a single value or an empty list, or another operator is given a list.

Validation refuses all of these before a rule can be submitted, so they should not reach
evaluation. The evaluator applies the same type check and does not rely on that.

### Rule references

A `rule_ref` is resolved against the rules that are **in effect for the declaration being decided**:
versions that are active, inside their validity window, and whose office and flow scopes match the
declaration.

| The referenced rule's expression is | `rule_ref` | `rule_ref` with `negated` |
|---|---|---|
| true (the rule fires) | true | false |
| false | false | true |
| unknown | unknown | unknown |

A `rule_ref` is also **unknown**, negated or not, when the referenced rule:

- **is not in effect**: it does not exist, is paused or retired, is outside its validity window, or
  is out of scope for this declaration. A rule never fires because another rule is absent;
- **takes part in a reference cycle**: it refers to itself, directly or through other rules.

Every rule on a cycle never fires, whatever else its expression contains and whatever the order in
which rules are evaluated. A rule outside the cycle that refers to one of them gets unknown from
that reference, and the usual propagation applies: it can still fire through another branch of an
`any_of`.

The API prevents both cases from being published. When a rule version is submitted for review,
every rule it references must have an active version, and the reference graph across active rules
must have no cycle. The evaluator's handling is a second line of defence, for example when a
referenced rule is paused later.

The referenced rule is still evaluated as a rule in its own right. If it fires, it produces its own
hit with its own recommendation, in addition to the hit of the rule that refers to it.

### Summary

| Situation | Result |
|---|---|
| Feature value is missing, or a list feature is empty | the comparison is unknown |
| Unknown feature | the comparison is unknown |
| Operator not allowed for the feature type | the comparison is unknown |
| Value of the wrong type for the feature or the operator | the comparison is unknown |
| `rule_ref` to a rule not in effect | unknown, negated or not |
| `rule_ref` to a rule on a reference cycle | unknown, negated or not |
| `rule_ref` to a rule whose expression is unknown | unknown, negated or not |
| `not` around something unknown | unknown |
| A rule on a reference cycle | never fires |
| A rule whose expression is unknown | does not fire |

## Limits and validation

An expression is checked twice.

**When it is parsed.** The structure must be valid:

- every node has a known `type` and only the fields of that type;
- `all_of` and `any_of` have at least one child;
- `field` is 1 to 128 characters, `rule_id` 1 to 64, `label` at most 120;
- `op` is one of the ten operators.

**When it is validated.** The content must make sense. Validation returns a list of issues, each
with the position of the node (`node[0]` is the root; nodes are numbered in depth-first order) and a
message.

| Check | Message |
|---|---|
| The feature exists | `Unknown feature '<field>'.` |
| The operator applies to the feature's type | `Operator '<op>' cannot be used on a <type> feature.` |
| `in` and `not_in` have a non-empty list | `'<op>' needs a non-empty list of values.` |
| Other operators have a single value | `'<op>' needs a single value, not a list.` |
| A numeric feature is compared with a number | `A numeric feature can only be compared with a number.` |
| A numeric feature's list holds only numbers | `A numeric feature can only be compared with numbers.` |
| A text or list feature is compared with text, including every item of a list | `A text feature can only be compared with text.` |
| A referenced rule exists | `Referenced rule '<rule_id>' does not exist.` |
| Nesting is at most 12 levels (the root is level 1) | `Nesting is deeper than 12 levels.` |
| The expression has at most 200 nodes | `Expression has more than 200 nodes.` |

The API validates an expression when a rule version is created or updated, and again when it is
submitted. A version with issues is refused with status 422 and the list of issues.

## Feature catalogue

A feature is a named value computed from one declaration. The catalogue is the complete list of
names a `comparison` may use. `GET /v1/features` returns it with the type, the description and the
operators allowed for each feature.

Every feature is a pure function of the declaration, so a decision can be reproduced from the stored
declaration alone. In 0.1 a rule cannot refer to a plugin signal; signals enter a decision through
the policy's thresholds.

### Dominant line and line lists

A declaration has one or more lines, and lines can differ in tariff code and origin. The catalogue
offers two views:

- **Declaration-level features** (`hs.chapter`, `hs.heading`, `hs.subheading`, `hs.code`, and
  `origin.country` when the declaration states no origin of its own) describe the **dominant line**:
  the line with the highest customs value. If several lines share the highest value, the one with
  the lowest line number is dominant.
- **Line-list features** (`lines.hs_codes`, `lines.hs_chapters`, `lines.origin_countries`) hold the
  distinct values across **all** lines. A comparison on them is true when any line matches.

Use `hs.*` to ask what the declaration is mostly about. Use `lines.*` to ask whether something
appears anywhere in it.

### Amounts

Amounts are in the declaration's own currency. The core does not convert currencies, so a threshold
on a value feature is expressed in the currency declarations are lodged in.

### Table

"Missing when" lists the cases in which the feature has no value and a comparison on it is
unknown. "Never" means the declaration model guarantees a value.

| Path | Type | Meaning | Missing when |
|---|---|---|---|
| `declaration.office` | string | Customs office of lodgement | Never |
| `declaration.flow` | string | `import`, `export` or `transit` | Never |
| `declaration.regime_code` | string | Customs procedure code | No regime code is declared |
| `declaration.customs_value` | number | Sum of the lines' customs values | Never |
| `declaration.gross_weight_kg` | number | Sum of the lines' gross weights, in kilograms | Never |
| `declaration.fob_value` | number | Declared FOB value | No FOB value is declared |
| `declaration.cif_value` | number | Declared CIF value | No CIF value is declared |
| `declaration.line_count` | number | Number of lines | Never |
| `declaration.container_count` | number | Number of containers; 0 when none is listed | Never |
| `importer.id` | string | Importer identifier | The importer has no identifier |
| `importer.name` | string | Importer name | Never |
| `importer.age_months` | number | Whole months between the importer's registration date and the date the declaration was registered | The registration date is unknown, or later than the declaration |
| `declarant.id` | string | Declarant identifier | No declarant, or no identifier |
| `declarant.name` | string | Declarant name | No declarant |
| `exporter.name` | string | Exporter name | No exporter |
| `origin.country` | string | Country of origin declared for the declaration; otherwise the dominant line's origin | Neither is declared |
| `hs.chapter` | string | First 2 digits of the dominant line's tariff code | Never |
| `hs.heading` | string | First 4 digits of the dominant line's tariff code | Never |
| `hs.subheading` | string | First 6 digits of the dominant line's tariff code | Never |
| `hs.code` | string | Full tariff code of the dominant line (6 to 12 digits) | Never |
| `lines.hs_codes` | string_list | Distinct tariff codes of all lines | Never |
| `lines.hs_chapters` | string_list | Distinct HS chapters of all lines | Never |
| `lines.origin_countries` | string_list | Distinct origin countries of all lines | No line declares an origin |
| `derived.cif_to_fob_ratio` | number | CIF value divided by FOB value | Either value is missing, or the FOB value is zero |
| `derived.value_per_kg` | number | Total customs value divided by total gross weight | The total gross weight is zero |
| `aggregated.distinct_origins` | number | Number of distinct origin countries across lines; 0 when none is declared | Never |
| `aggregated.distinct_hs_chapters` | number | Number of distinct HS chapters across lines | Never |
| `aggregated.max_line_value` | number | Highest customs value of a single line | Never |
| `aggregated.min_line_value_per_kg` | number | Lowest customs value per kilogram among the lines that have a gross weight above zero | No line has a gross weight above zero |

Notes:

- Country codes are two letters and tariff codes are digits only, as required by the declaration
  model.
- `importer.age_months` counts completed months. An importer registered on 20 December and a
  declaration registered on 15 June of the next year give 5, not 6.
- Operators per type are listed under [Operators](#operators): `number` features take the equality,
  ordering and set operators; `string` features take equality, set and text operators;
  `string_list` features take set and text operators.

## Triggers

When a rule fires, its hit carries **triggers**: the conditions that matched, each with the value
that made it match. Triggers are stored with the decision and are what an officer or an auditor
reads to understand why the rule fired.

A trigger has four fields:

| Field | Content |
|---|---|
| `field` | The feature path, or `rule:<rule_id>` for a rule reference |
| `op` | The operator, or `fired` / `not_fired` for a rule reference |
| `expected` | The value written in the rule |
| `actual` | The value computed from the declaration |

How each node type contributes:

| Node | Triggers reported when it matches |
|---|---|
| `comparison` | One trigger with the feature's actual value. Numbers are reported as floating-point values; a list feature reports the whole list. |
| `all_of` | The triggers of all children, in order |
| `any_of` | The triggers of the children that are true. Children that are false or unknown contribute nothing. |
| `not` | None. A negation is true because its child is false, so there is no matching value to show. |
| `rule_ref` | One trigger: `field` is `rule:<rule_id>`, `op` is `fired` (or `not_fired` when negated), `expected` is `true`, and `actual` is `"true"` when the referenced rule fired and `"false"` when its condition was false. |

Hits are returned in the order in which the rules were evaluated. A decision records every rule
that fired, not only the ones that determined the outcome.

## Worked examples

### Example 1: a new importer declaring low-value footwear

The rule:

```json
{
  "type": "all_of",
  "children": [
    { "type": "comparison", "field": "hs.chapter", "op": "equals", "value": "64" },
    { "type": "comparison", "field": "importer.age_months", "op": "less_than", "value": 6 },
    { "type": "comparison", "field": "derived.value_per_kg", "op": "less_than", "value": 25 }
  ]
}
```

The declaration (only the fields that matter):

| Field | Value |
|---|---|
| Registered | 15 June 2026 |
| Importer registered on | 20 December 2025 |
| Single line | tariff code `64039900`, customs value 10 000, gross weight 500 kg |

Evaluation:

| Condition | Feature value | Result |
|---|---|---|
| `hs.chapter equals "64"` | `"64"` (dominant line `64039900`) | matches |
| `importer.age_months less_than 6` | `5` (5 completed months) | matches |
| `derived.value_per_kg less_than 25` | `20` (10 000 / 500) | matches |

All three children match, so the rule fires. Its hit carries these triggers:

```json
[
  { "field": "hs.chapter", "op": "equals", "expected": "64", "actual": "64" },
  { "field": "importer.age_months", "op": "less_than", "expected": 6, "actual": 5.0 },
  { "field": "derived.value_per_kg", "op": "less_than", "expected": 25, "actual": 20.0 }
]
```

If the importer's registration date were not known, `importer.age_months` would be missing and the
second comparison unknown. The other two are true, so the `all_of` would be unknown and the rule
would not fire.

### Example 2: a small line inside a consignment dominated by something else

Two rules. The first, `R-0A1B2C3D4E`, fires when any line is in chapter 61 and any line originates
from a listed country:

```json
{
  "type": "all_of",
  "label": "Chapter 61 goods and a listed origin",
  "children": [
    { "type": "comparison", "field": "lines.hs_chapters", "op": "contains", "value": "61" },
    { "type": "comparison", "field": "lines.origin_countries", "op": "in", "value": ["AA", "BB"] }
  ]
}
```

The second reuses it. It fires when the first rule fires **and** chapter 61 is not what the
declaration is mostly about:

```json
{
  "type": "all_of",
  "children": [
    { "type": "rule_ref", "rule_id": "R-0A1B2C3D4E" },
    {
      "type": "not",
      "child": { "type": "comparison", "field": "hs.chapter", "op": "equals", "value": "61" }
    },
    {
      "type": "comparison",
      "field": "aggregated.distinct_hs_chapters",
      "op": "greater_than_or_equals",
      "value": 2
    }
  ]
}
```

The declaration has two lines:

| Line | Tariff code | Customs value | Origin |
|---|---|---|---|
| 1 | `61091000` | 100 | `AA` |
| 2 | `87032390` | 90 000 | `CC` |

Line 2 has the highest customs value, so it is the dominant line.

| Feature | Value |
|---|---|
| `hs.chapter` | `"87"` |
| `origin.country` | `"CC"` |
| `lines.hs_chapters` | `["61", "87"]` |
| `lines.origin_countries` | `["AA", "CC"]` |
| `aggregated.distinct_hs_chapters` | `2` |

Evaluation of the first rule: `lines.hs_chapters contains "61"` matches and
`lines.origin_countries in ["AA", "BB"]` matches, so it fires. A rule written with
`hs.chapter equals "61"` would not have fired, because the dominant line is in chapter 87.

Evaluation of the second rule:

| Condition | Result |
|---|---|
| `rule_ref R-0A1B2C3D4E` | matches: the referenced rule fired |
| `not (hs.chapter equals "61")` | matches: the comparison is false, the dominant chapter is 87 |
| `aggregated.distinct_hs_chapters greater_than_or_equals 2` | matches: 2 |

The second rule fires with two triggers. The `not` node contributes none.

```json
[
  { "field": "rule:R-0A1B2C3D4E", "op": "fired", "expected": true, "actual": "true" },
  {
    "field": "aggregated.distinct_hs_chapters",
    "op": "greater_than_or_equals",
    "expected": 2,
    "actual": 2.0
  }
]
```

The decision records two hits, one per rule, each with its own recommendation.
