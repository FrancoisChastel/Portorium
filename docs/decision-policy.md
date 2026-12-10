# Decision policy

The **decision policy** is the document that says how independent risk signals become one outcome
for a declaration: a channel and a control type. It is data, not code. It is versioned, written by
one person and approved by another, and every decision records the policy version it was taken
under.

The policy defines:

- the administration's own **channels** and **control types**, in order of strictness;
- the **thresholds** at which a plugin signal calls for a channel;
- the **random control group**: its rates, its segments and what a selected declaration gets.

This document is the reference for Portorium 0.1, with the standing of 0.2
([ADR 0015](adr/0015-a-control-once-ordered-stands.md)). The implementation is in
[`src/portorium/decisions/`](../src/portorium/decisions/) (`policy.py`, `sampler.py`, `engine.py`,
`standing.py`), and the behaviour below is pinned by `tests/unit/test_engine.py` and
`tests/unit/test_standing.py`. Rule conditions are described in
[rule-language.md](rule-language.md) and plugin signals in [plugins.md](plugins.md).

## Contents

- [The policy document](#the-policy-document)
- [Inputs to a decision](#inputs-to-a-decision)
- [Composition algorithm](#composition-algorithm)
- [Plugin signals](#plugin-signals)
- [The random control group](#the-random-control-group)
- [The standing: a control, once ordered, stands](#the-standing-a-control-once-ordered-stands)
- [What a decision contains](#what-a-decision-contains)
- [What is stored, and how a decision is reproduced](#what-is-stored-and-how-a-decision-is-reproduced)
- [Lifecycle of a policy](#lifecycle-of-a-policy)
- [Worked examples](#worked-examples)

## The policy document

A complete example. The channel and control-type names are this example's choice; a policy can use
any names.

```json
{
  "channels": ["green", "orange", "red"],
  "control_types": ["none", "documentary", "scanner", "physical"],
  "signal_thresholds": [
    {
      "signal": "ml-scorer.p_fraud",
      "at_least": 0.7,
      "channel": "red",
      "control_type": "physical"
    },
    {
      "signal": "ml-scorer.p_fraud",
      "at_least": 0.4,
      "channel": "orange",
      "control_type": "documentary"
    },
    {
      "signal": "value-outlier.low_value_per_kg",
      "at_least": 0.8,
      "channel": "orange",
      "control_type": "scanner"
    }
  ],
  "random": {
    "default_rate": 0.02,
    "segment_by": ["office", "flow"],
    "rates": { "OFF-01:import": 0.05 },
    "channel": "orange",
    "control_type": "documentary"
  }
}
```

### Fields

| Field | Type | Rule |
|---|---|---|
| `channels` | list of codes | 2 to 8 codes, no duplicates, ordered from **least to most strict**. The first is the default channel. |
| `control_types` | list of codes | 1 to 12 codes, no duplicates, ordered from **least to most strict**. The first is the default control type. |
| `signal_thresholds` | list | Optional, at most 64 entries. See below. |
| `random` | object | Required. See below. |

A **code** is 1 to 32 characters: a lowercase letter followed by lowercase letters, digits or
underscores. The order of the two lists is what "stricter" means everywhere in this document.

The **default outcome** is the first channel with the first control type: `green` / `none` in the
example.

### `signal_thresholds[]`

Each entry says: when this signal reaches this score, the declaration warrants this outcome.

| Field | Type | Rule |
|---|---|---|
| `signal` | string | `<plugin id>.<signal name>`, for example `ml-scorer.p_fraud`. See [Plugin signals](#plugin-signals). |
| `at_least` | number | Between 0 and 1. The threshold is met when the score is greater than or equal to it. |
| `channel` | code | Must be one of `channels`. |
| `control_type` | code | Must be one of `control_types`. |

One signal can have several thresholds, as `ml-scorer.p_fraud` does in the example. A policy with no
thresholds is valid: decisions then depend on rules and the random control group only.

A threshold may name the default channel. It then sets the control type for a declaration that
nothing sends to a stricter channel.

### `random`

| Field | Type | Rule |
|---|---|---|
| `default_rate` | number | Between 0 and 1. The share of declarations selected in a segment that has no rate of its own. |
| `segment_by` | list | Optional, `["office", "flow"]` by default. Any of `office`, `flow`, `regime_code`, `hs_chapter`, in the order that builds the segment key. |
| `rates` | object | Optional. Maps a segment key to a rate between 0 and 1. A key must have one colon-separated part per entry of `segment_by`, in the same order; a `flow` part must be `import`, `export` or `transit`, and an `hs_chapter` part two digits. Any other key is rejected. |
| `channel` | code | Must be one of `channels`, and must be stricter than the default channel. |
| `control_type` | code | Must be one of `control_types`. |

### What makes a document invalid

A policy document is rejected when:

- it has a field that is not listed above;
- `channels` has fewer than 2 or more than 8 codes, or `control_types` is empty or has more than 12;
- either list contains a duplicate;
- a threshold or `random` names a channel or a control type that the lists do not define;
- `random.channel` is the default channel;
- a rate or `at_least` is outside 0 to 1;
- a `signal` is not of the form `<plugin id>.<signal name>`.

## Inputs to a decision

The engine is a pure function of six inputs:

| Input | Where it comes from |
|---|---|
| The declaration | The request to `POST /v1/decisions` |
| The effective rules | Rule versions that are active, inside their validity window and in scope for the declaration's office and flow |
| The signals | Scores returned by the enabled signal-provider plugins for this declaration |
| The policy | The active policy version |
| The sampling seed | `PORTORIUM_SAMPLING_SEED`, a secret |
| The seed identifier | `PORTORIUM_SAMPLING_SEED_ID`, a public label |

The same inputs always give the same result. The engine reads no clock, no database and no network.

A seventh stored input is applied after the engine: the **standing**, what the declaration's lower
versions were given ([below](#the-standing-a-control-once-ordered-stands)). It is derived from
decisions already stored, by a pure function, and stored with the result.

## Composition algorithm

Signals are **composed, never averaged**. No score is blended with another, and a strong indication
is never diluted by a weak one.

### Step 1: evaluate the rules

Every effective rule is evaluated against the declaration. Each rule that fires gives a **hit** with
the rule's recommended channel, its recommended control type and whether the rule is mandatory.

A hit whose channel or control type is not in the policy's vocabulary takes no part in composition.
It is still reported among the decision's rule hits, with a warning that names the rule. The API
prevents this situation (a rule cannot be submitted with a channel the active policy does not
define, and a policy cannot be approved while an active rule uses a channel it does not define); the
warning exists so that nothing is dropped silently if it happens anyway.

### Step 2: find the baseline

Work through the channels **from the strictest down to the least strict**, the default channel
included. For each channel, in this order:

1. **Rule hits.** If one or more hits recommend this channel, the baseline is this channel, with the
   strictest control type among those hits. Stop.
2. **Signal thresholds.** Otherwise, if one or more thresholds for this channel are met, the
   baseline is this channel, with the strictest control type among the thresholds that are met.
   Stop.

If nothing calls for any channel, the baseline is the **default outcome**.

Consequences:

- **The strictest channel wins.** A signal that calls for `red` outranks a rule hit that recommends
  `orange`.
- **Within a channel, rule hits take precedence over signals.** If a rule recommends `red` with
  `documentary` and a signal threshold calls for `red` with `physical`, the baseline is `red` /
  `documentary`. The thresholds for that channel are not consulted once a rule has hit it.
- **Within a layer, the strictest control type wins.** Two rules recommending `red`, one with
  `documentary` and one with `physical`, give `red` / `physical`.
- **The default channel is a channel like the others.** A rule that recommends `green` with
  `documentary` gives `green` / `documentary` when nothing calls for a stricter channel, and the
  rule is named as the basis.
- A threshold is met only by a signal that is present. An unavailable signal meets no threshold.

The decision records its **basis**: which layer determined the baseline (`rules`, `signals` or
`default`), with the identifiers of the rules or the names of the signals involved. The layer is
`default` only when no rule hit and no threshold called for any channel.

### Step 3: apply the mandatory floor

A rule can be marked **mandatory**. The control type of every mandatory rule that fired is a floor
on the baseline's control type, whichever channel won:

- the baseline's control type becomes the strictest of its own and those of the mandatory hits;
- the channel does not change.

For example, a mandatory rule recommending `orange` / `scanner` and another rule recommending `red`
/ `documentary` give `red` / `scanner`.

### Step 4: apply the random control group

The random draw is made for every declaration, independently of steps 1 to 3. It is applied last.
If the declaration is **not selected**, the outcome is the baseline. If it **is selected**:

| Part of the outcome | Value |
|---|---|
| Channel | The stricter of the baseline's channel and `random.channel` |
| Control type | The stricter of the baseline's control type and `random.control_type` |

A selection only ever raises an outcome. Neither the channel nor the control type goes down, so a
control type set by a mandatory rule survives a selection.

The baseline is kept in the decision next to the outcome. See
[The random control group](#the-random-control-group).

### In short

```text
hits      = rules that fire, limited to the policy's vocabulary
baseline  = first match, from the strictest channel down to the least strict:
              rule hits for the channel        -> channel, strictest control type among them
              met thresholds for the channel   -> channel, strictest control type among them
            otherwise the default outcome
baseline  = baseline with control type raised to the strictest mandatory hit
outcome   = baseline; if the declaration is selected, channel and control type are each
            raised to at least the policy's random channel and control type
```

## Plugin signals

A signal is a score between 0 and 1 produced by a signal-provider plugin for one declaration. Higher
means more reason to control.

### Naming

The policy refers to a signal as `<plugin id>.<signal name>`:

- the plugin id is the `id` of the plugin's manifest: lowercase letters, digits and hyphens;
- the signal name is one of the names the plugin declares in its manifest: lowercase letters, digits
  and underscores.

`ml-scorer.p_fraud` is the signal `p_fraud` of the plugin `ml-scorer`.

### How signals are obtained

During `POST /v1/decisions` the core calls every enabled signal provider in parallel, each with the
timeout declared in its manifest. A signal that a plugin returns without having declared it is
dropped, and the drop is noted in the record of that call.

### When a signal is unavailable

A plugin can be disabled, time out, fail or return an invalid answer. None of these fails the
decision.

- The decision proceeds with the signals that did arrive.
- A threshold on a signal that did not arrive is not met. The signal is not assumed to be low, and
  it is not assumed to be high: it is absent.
- The decision lists in `unavailable_signals` every signal that the policy has a threshold for and
  that no plugin supplied.
- The decision stores one record per plugin called, with its status (`ok`, `timeout`, `error` or
  `invalid_response`), its duration, the plugin version and the model version it reported.

An operator can therefore tell, for any decision, whether it was taken with or without each signal.

A signal that no threshold refers to has no effect on the outcome. It is still stored with the
decision.

## The random control group

The random control group is the only unbiased sample an administration has. Rule and model
performance can only be measured against declarations that were selected for no reason at all. The
design protects that property.

### The draw

For each declaration:

```text
digest = HMAC-SHA256(key = seed, message = declaration_id)
draw   = (first 8 bytes of digest, as a big-endian integer) / 2^64
```

`draw` is a number in the range 0 (included) to 1 (excluded). The declaration is selected when
`draw` is **less than** the rate of its segment. A rate of 0 selects nothing; a rate of 1 selects
everything.

Properties:

- **Reproducible.** Anyone who holds the seed can recompute a past draw.
- **Unpredictable.** Without the seed, nobody can tell whether a declaration will be selected.
- **One draw per declaration.** The draw depends on the declaration identifier only, not on its
  version or content, so resubmitting or amending gives no second draw. Each version is compared
  with the rate of its own segment under the policy it is decided with: an amendment that keeps
  the segment and the rate keeps the selection, but one into a segment with a lower rate, or
  decided under a policy with a lower rate, can leave that version unselected.
- **Independent of every other layer.** The draw is computed for every declaration, whether or not a
  rule fired or a signal was high. Nothing filters declarations before the draw.

The seed must be at least 32 bytes. It is a secret: a decision records the seed's public identifier
(`seed_id`), never the seed.

**What an amendment can still do.** In statistics, selection is sticky: a declaration selected at
any version stays in the control group, counted once at its first selected version (see "The
decision index" in `architecture.md`), so amendments do not bias the control group. Selection
itself is not sticky: an amendment into a segment with a lower rate can unselect the new version.
It cannot lower its outcome, though: the version is held at its
[standing](#the-standing-a-control-once-ordered-stands). A declaration lodged again under a new
identifier has no standing and gets a fresh draw; deployments should not invalidate a
declaration once a control has been notified until the control has been performed, in the
declaration system. The core lists the declarations amended after a control channel, for
analysts.

### Segments and rates

A declaration belongs to one **segment**. The segment key is built from the fields listed in
`segment_by`, in order, joined by a colon.

| `segment_by` value | Taken from |
|---|---|
| `office` | The declaration's office |
| `flow` | `import`, `export` or `transit` |
| `regime_code` | The declaration's regime code, or `-` when it has none |
| `hs_chapter` | The first two digits of the dominant line's tariff code (the line with the highest customs value) |

With the default `["office", "flow"]`, an import declaration lodged at office `OFF-01` is in segment
`OFF-01:import`.

The rate applied is `rates[<segment key>]` when the policy has an entry for that exact key, and
`default_rate` otherwise. In the example policy, imports at `OFF-01` are sampled at 5% and
everything else at 2%.

A key in `rates` that could never match a declaration is refused when the policy is created, so a
typing mistake cannot silently leave a segment on the default rate: with `["office", "flow"]`,
`OFF-01` (one part), `OFF-01:import:IM4` (three parts) and `OFF-01:imports` (not a flow) are all
rejected. The office and regime parts are not checked against a list, because the policy does not
know the administration's offices. An identifier may itself contain a colon; an office or regime
code that does cannot be given a rate of its own.

The draw itself does not depend on the segment. The segment only selects the rate the draw is
compared with.

### Effect on the outcome

A selected declaration is raised to at least `random.channel` and `random.control_type`, as
described in [step 4](#step-4-apply-the-random-control-group). The selection never lowers either,
so a declaration that a rule already sent to a stricter channel stays there, and keeps a stricter
control type.

### The baseline is kept

Every decision stores two outcomes:

- `baseline`: what rules, signals and mandatory floors gave, before the random selection;
- `outcome`: what the declaration actually gets.

For a declaration that was not selected, the two are equal. For a selected declaration, the baseline
shows what the system would have done without the selection. Comparing inspection results of
selected declarations with their baselines is what measures how well the rules and signals target.

The decision also stores the draw's details: whether the declaration was selected, the seed
identifier, the segment, the rate applied and the draw value.

## The standing: a control, once ordered, stands

An amendment never lowers an outcome ([ADR 0015](adr/0015-a-control-once-ordered-stands.md)). After
the engine has decided a version on its own content, its channel and its control type are each
raised, separately, to at least its **standing**: the strictest channel and the strictest control
type given to any lower version of the declaration (the outcome stored for it, after its own
standing), each in the order of the policy the new version is decided under.

- A lower version's channel or control type at its own policy's default gives nothing.
- A code the current policy defines takes its rank there. One it does not define gives the current
  policy's strictest, with a warning in `standing.warnings`.
- There is a standing when one part is above the current policy's default; it stands since the
  lowest version that gave such a part.
- Every lower version counts, not only the one before: versions stored before 0.2 were not held.

The standing raises and never lowers; the baseline, the basis and the draw are not changed, so a
version can be held at a control and not selected. The outcome before the standing is kept as
`unheld`.

```text
outcome = engine outcome; if there is a standing, its channel and its control type are each
          raised to at least the standing's
```

With the example policy, version 1 sent to `red` / `physical` by a rule, and version 2 amended out
of it:

| Version 2 | Value |
|---|---|
| Baseline | `green` / `none`, basis `default` |
| Unheld | `green` / `none` |
| Standing | since version 1, `red` / `physical` |
| Outcome | `red` / `physical` |

**Versions are decided in order.** A version lower than the highest one already decided is refused
with `409 version_out_of_order` (`details.highest_version` names it), before any plugin is called.
A version already decided is answered from what was stored, whatever versions came after it. The
decisions of a declaration are taken one at a time, so a version's lower versions never change
after it is decided.

## What a decision contains

The engine returns a result with these fields. The API stores it in full.

| Field | Content |
|---|---|
| `outcome` | The channel and control type the declaration gets |
| `baseline` | The channel and control type before the random selection |
| `basis` | `layer` (`rules`, `signals` or `default`), `rule_ids` and `signals`: what determined the baseline in step 2 |
| `random` | `selected`, `seed_id`, `segment`, `rate`, `draw` |
| `rule_hits` | Every rule that fired, with its version, title, recommendation, mandatory flag and triggers. Includes hits that did not determine the outcome and hits outside the policy's vocabulary. |
| `signals` | The signals received, by name |
| `unavailable_signals` | Signals the policy has a threshold for that were not received |
| `warnings` | One message per hit whose recommendation the policy does not define |
| `unheld` | The engine's outcome, before the standing raised it. Only when there is a standing |
| `standing` | `since_version`, `channel`, `control_type` and `warnings`: what the lower versions gave. Only when there is a standing |

A result without a standing has neither of the last two keys, exactly as results stored by 0.1.

`basis` describes step 2 only. A control type raised by a mandatory rule (step 3) or by the random
selection (step 4) does not change it; the mandatory rule appears in `rule_hits` and the selection
in `random`.

## What is stored, and how a decision is reproduced

A stored decision holds everything the engine was given, so the engine can be run again on the same
inputs.

| Stored | Purpose |
|---|---|
| The declaration snapshot, with its identifier and version | The exact input. Every feature a rule uses is computed from it. |
| The list of rule versions evaluated (identifier and version), including those that did not fire | Rule content never changes once published, so the same rules can be loaded again. |
| The full result, including the signals received and the standing | The signals and the standing are replayed from here; plugins are not called again. |
| One record per plugin call | Which plugins contributed, their versions and model versions, and which failed |
| The policy version | An approved policy never changes. |
| The seed identifier | Which seed the draw was made with |
| The outcome and the baseline, as separate columns, and the control type before the standing (`unheld_control_type`, empty without one) | For querying: the waiting list reads the last |
| The engine version, the time of the decision and who requested it | Provenance |

`POST /v1/decisions/{id}/verify` re-runs the engine on the stored declaration, the stored rule
versions, the stored signals and the stored policy version, holds the result at the stored
standing, and compares it with what was stored. For every decision an engine that holds stored
(engine version `0.2.0.dev0` or later, by PEP 440) and for any result that has a standing, it also
derives the standing again from the declaration's lower versions, a missing standing counting as
none, and reports any difference as `standing.since_version`, `standing.channel`,
`standing.control_type` or `standing.warnings` (`standing.inputs` when they cannot be read). A
decision stored by 0.1 was not held and is not checked. The `unheld_control_type` column must
repeat the result's `unheld` control type. It answers with one of three statuses:

| Status | Meaning |
|---|---|
| `reproduced` | The engine gives the stored result. |
| `mismatch` | It does not. The response lists the differences. |
| `seed_unavailable` | The decision was drawn with a seed other than the one the service is configured with, so the draw cannot be recomputed. |

Decisions are also idempotent. A decision is keyed by the declaration identifier and version:
sending the same version with the same content returns the stored decision, and an amendment must
carry a version higher than every version already decided (`409 version_out_of_order`
otherwise).

## Lifecycle of a policy

A policy version has one of four statuses: `draft`, `active`, `superseded` or `rejected`.

| Step | Route | Who |
|---|---|---|
| Create a draft | `POST /v1/policies` | `policies:write` |
| Approve: the draft becomes active and the previous active version becomes superseded | `POST /v1/policies/{version}/approve` | `policies:approve`, and **not the person who created the draft** |
| Reject, with a comment | `POST /v1/policies/{version}/reject` | `policies:approve` |
| Read | `GET /v1/policies`, `GET /v1/policies/active`, `GET /v1/policies/{version}` | `policies:read` |

Rules:

- One policy version is active at a time. Until a first policy is approved, `POST /v1/decisions` is
  refused with the code `no_active_policy`.
- An approved policy is never edited. A change is a new version that goes through approval.
- A policy cannot be approved while an active or paused rule recommends a channel or a control type
  that the new document does not define. The refusal lists those rules.
- When a rule version is submitted for review, its channel and control type must be in the active
  policy's vocabulary.

## Worked examples

All three use the [example policy](#the-policy-document) above.

### Example 1: a high signal outranks a rule on a lower channel

| Input | Value |
|---|---|
| Rule hits | `R-1A2B3C4D5E` recommends `orange` / `scanner` |
| Signals | `ml-scorer.p_fraud` = 0.74; `value-outlier.low_value_per_kg` = 0.20 |
| Random draw | not selected |

Composition, from the strictest channel down:

1. `red`: no rule hit. The threshold `ml-scorer.p_fraud` at least 0.7 is met. Stop.

| Result | Value |
|---|---|
| Baseline | `red` / `physical` |
| Basis | layer `signals`, signal `ml-scorer.p_fraud` |
| Outcome | `red` / `physical` |
| Rule hits | `R-1A2B3C4D5E` is recorded, although it did not determine the outcome |

Had a rule recommended `red` / `documentary` as well, the outcome would have been `red` /
`documentary` with basis `rules`: at the same channel, a rule hit takes precedence over the signal.

### Example 2: a mandatory rule sets the control type on a stricter channel

| Input | Value |
|---|---|
| Rule hits | `R-AAAA000001` recommends `orange` / `scanner` and is **mandatory**; `R-BBBB000002` recommends `red` / `documentary` |
| Signals | `ml-scorer.p_fraud` = 0.10; `value-outlier.low_value_per_kg` = 0.20 |
| Random draw | not selected |

1. `red`: `R-BBBB000002` hits. The baseline is `red` / `documentary`. Stop.
2. Mandatory floor: `scanner` is stricter than `documentary`, so the control type becomes `scanner`.

| Result | Value |
|---|---|
| Baseline | `red` / `scanner` |
| Basis | layer `rules`, rule `R-BBBB000002` |
| Outcome | `red` / `scanner` |

### Example 3: nothing fires, a signal is missing, and the declaration is selected

An import declaration lodged at office `OFF-01`.

| Input | Value |
|---|---|
| Rule hits | none |
| Signals | none: the `ml-scorer` plugin timed out, and `value-outlier` is disabled |
| Random draw | segment `OFF-01:import`, rate 0.05, draw 0.0312 (an illustrative value) |

1. `red`: no rule hit; the threshold's signal is absent, so it is not met.
2. `orange`: no rule hit; both thresholds' signals are absent, so neither is met.
3. `green`: no rule hit, and the policy has no threshold for it.
4. Nothing called for a channel, so the baseline is the default outcome.
5. The draw 0.0312 is less than the rate 0.05, so the declaration is selected. Channel and control
   type are each raised to the policy's random outcome: `orange` / `documentary`.

| Result | Value |
|---|---|
| Baseline | `green` / `none` |
| Basis | layer `default` |
| Outcome | `orange` / `documentary` |
| Random | selected, segment `OFF-01:import`, rate 0.05 |
| Unavailable signals | `ml-scorer.p_fraud`, `value-outlier.low_value_per_kg` |

The decision was taken, and it records that it was taken without either signal.

The selection raises and never lowers. With the same draw:

| Baseline | Outcome |
|---|---|
| `red` / `none`, from a rule | `red` / `documentary` |
| `green` / `physical`, from a mandatory rule | `orange` / `physical` |
