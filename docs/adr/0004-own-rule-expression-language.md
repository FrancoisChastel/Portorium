# 0004. Own rule expression language

- Status: accepted
- Date: 2026-12-04

## Context

Rules are written by risk analysts, reviewed by a second person, stored for years and shown to
officers as the reason for a control. The condition must be data (storable, diffable, reviewable),
safe to evaluate, and explainable match by match.

## Decision

A small JSON tree language: comparisons on a fixed feature catalogue, combined with `all_of`,
`any_of` and `not`, plus `rule_ref` to reuse another rule. The evaluator is about two hundred lines
and returns, for each rule that fires, the conditions that matched and the values that made them
match.

## Consequences

- A rule can only read catalogue features, each a pure function of the declaration. There is no way
  to express I/O, loops or arbitrary code.
- Validation is exact: unknown feature, operator not allowed for the feature's type, wrong value
  type, missing reference.
- Matching rules can be explained to an officer in plain terms.
- New capabilities (aggregations, plugin signals as features) are added to the catalogue, not to the
  grammar.
- We maintain the language ourselves.

## Alternatives considered

- **JsonLogic.** A general expression language: more than needed, no typed feature catalogue, and no
  record of what matched.
- **CEL or a Python subset.** Text expressions are harder to build an editor for and to diff, and
  need a sandbox.
- **SQL predicates.** Tie rules to one storage schema and cannot run against a single in-flight
  declaration without a database round trip.
