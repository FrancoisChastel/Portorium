# Architecture decision records

A record captures one decision with lasting consequences: the context, what was chosen, and what
follows from it. Records are numbered and never rewritten; a later record supersedes an earlier one.

To propose a decision, copy `0000-template.md`, give it the next number, and open a pull request.

| No. | Decision |
|---|---|
| [0001](0001-python-core-with-a-pure-kernel.md) | Python core with a pure decision kernel |
| [0002](0002-agpl-core-and-out-of-process-plugins.md) | AGPL core and out-of-process plugins |
| [0003](0003-composition-policy-as-data.md) | Composition policy as data |
| [0004](0004-own-rule-expression-language.md) | Own rule expression language |
| [0005](0005-secret-seeded-sampling.md) | Secret-seeded sampling for the random control group |
| [0006](0006-outcomes-as-append-only-revisions.md) | Inspections with recorded provenance, and signed reports that can be re-verified |
| [0007](0007-performance-against-the-control-group.md) | Rule and signal performance against the random control group (hybrid lift, weighted, with intervals) |
| [0008](0008-signals-and-aggregations-as-rule-inputs.md) | Plugin signals and aggregations over lines as rule inputs (deferred to 0.3) |
| [0009](0009-assistant-protocol.md) | Text to finding, called by the core; the streaming assistant protocol later |
| [0010](0010-console-in-the-core-repository.md) | A web console in the core repository, served by the API |
| [0011](0011-settings-and-languages.md) | Display settings, control-type configuration and languages as audited data |
| [0012](0012-officer-performance-self-view.md) | An officer's own performance view, in balanced pairs, without ranking (deferred to 0.3) |
| [0013](0013-officer-view-not-labelled.md) | Officers' screens do not label random checks; they are not blind |
| [0014](0014-officer-accounts-cannot-reveal-the-draw.md) | An officer's account cannot also reveal or shape the draw |
| [0015](0015-a-control-once-ordered-stands.md) | A control, once ordered, stands: an amendment never lowers an outcome |
