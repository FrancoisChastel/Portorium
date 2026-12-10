# 0008. Plugin signals and aggregations over lines as rule inputs

- Status: accepted, implementation deferred to 0.3 (plan revision 6: 0.2 focuses on recording inspections)
- Date: 2026-12-08

## Context

In 0.1 a rule sees only the features computed from the declaration. Two needs go beyond that:

- testing a plugin's score inside a rule, for example "a new importer **and** a valuation score
  above 0.6", which a policy threshold cannot express;
- aggregating over lines, for example "the value of lines from one origin" or "the number of lines
  in chapter 85", which the fixed `aggregated.*` features do not cover.

Every decision must remain reproducible from what is stored with it (design rule 2).

## Decision

**Signals.** A rule may compare `signals.<plugin-id>.<signal>`, a number between 0 and 1. A missing
signal makes the comparison unknown, so the rule does not fire (design rule 4). A trigger on a
signal records the plugin version and model version that produced the score. At submission, a
referenced signal must be declared by a registered, enabled signal provider. Replay uses the
signals stored with the decision, as it already does.

**Aggregations.** A new `aggregate` node holds the aggregation inside the rule:

```json
{ "type": "aggregate",
  "spec": { "op": "sum", "field": "line.customs_value",
            "where": { "type": "comparison", "field": "line.origin_country", "op": "equals", "value": "CN" } },
  "op": "greater_than", "value": 50000 }
```

The aggregation is approved together with the rule, and the rule version is immutable, so a
decision stays reproducible without any new table or version pinning.

**Keeping the aggregation choice reversible.** The specification is its own model, `AggregateSpec`,
in its own module, computed by one pure function. The node only wraps a spec and a comparison.

- To move to shared, separately approved definitions later, add stored definitions whose body is
  the same `AggregateSpec` and expose them as `custom.<name>` features. Rules that hold inline
  aggregations keep working, and no data migration is needed.
- To back out before a release, delete the module and the node type. Nothing else depends on them.

**Compatibility.** New fields in a decision's result or triggers are omitted when empty, so
decisions stored by earlier releases still verify. `tests/api/test_golden_replay.py` enforces this.

## Consequences

- Authors can write conditions that mix the declaration and plugin scores, and still read why a
  rule fired.
- A rule on a signal is only as available as its plugin. Disabling a plugin stays possible as an
  emergency lever, and the response lists the active rules that depend on it.
- The same aggregation written in several rules is repeated, not shared.

## Alternatives considered

- **Shared aggregation definitions with their own lifecycle.** Reusable and listable in the feature
  catalogue, but each one needs approval, every rule must pin the version it uses, and picking up a
  change means a new version of every rule that uses it. Left open as a later step, described above.
- **Signals only through policy thresholds.** Keeps rules simple, but cannot express a combination
  of a signal with declaration facts.
- **Letting a missing signal count as 0.** It would make a failing plugin silently relax the rules.
