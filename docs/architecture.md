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
| `declarations` | The canonical declaration model. Connectors translate into it |
| `rules` | Expression language, feature catalogue, evaluator; rule versions and their lifecycle |
| `decisions` | Policy document, sampler and the pure engine; policy versions; stored decisions and replay |
| `index` | The decision index: narrow append-only rows per decision, the control-group unit, the amendment flag and the repair command |
| `outcomes` | The finding taxonomy and its versions; see [outcomes.md](outcomes.md) |
| `configuration` | Deployment settings: languages, labels, inspection sections and checklists, and their versions; see [settings.md](settings.md) |
| `plugins` | Contract, registry, signal client, delegated tokens |
| `audit` | Hash-chained append-only log |
| `auth` | Token verification, roles and permissions, platform signing keys |

### The kernel

The expression evaluator, the sampler and the engine are pure functions: no database, no network,
no clock. `decide(declaration, rules, signals, policy, seed, seed_id)` always returns the same
`DecisionResult` for the same arguments. The service layer around it gathers the arguments and
stores the result. This split is what makes replay honest: replay calls the same function with the
stored arguments.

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
    A->>D: decision + audit entry + index rows (one transaction)
    A-->>X: decision
```

1. **Idempotency.** A decision is keyed by `(declaration_id, version)`. Sending the same version
   again returns the stored decision. Sending different content under the same version is refused:
   an amendment carries a higher version.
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
6. **Persistence.** The decision, its audit entry and its rows in the decision index are written in
   one transaction.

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
| Outcome, baseline, basis, rule hits with triggers | The rationale shown to an officer or an auditor |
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
- **Replay.** The engine is run again on the stored inputs and must give the stored result. This
  needs the seed the decision was drawn with; when another seed is configured the answer is
  `seed_unavailable`, unless the binding or index check already found a difference.

### Who sees what

A decision has two views. The **summary** (identifier, declaration, channel, control type, policy
version, time) is what a caller with `decisions:read` gets; that is all a connector's `integrator`
role has. The **full** view adds everything in the table above and needs `decisions:inspect`, which
officers, rule authors, approvers, administrators and auditors have. A system that can submit any
declaration it likes therefore learns the outcome, not which rule fired or whether the random
control group selected it.

## The decision index

Statistics need to count decisions by segment, rule version or signal without opening the JSON of
every stored decision. The index holds the same facts in narrow, append-only tables, written in
the transaction that stores the decision: if writing the index fails, the decision is not stored.

| Table | One row per | Holds |
|---|---|---|
| `rule_sets` | Distinct set of rule versions evaluated together | Its members, keyed by the SHA-256 of the sorted list. Shared by every decision that evaluated that set, and inserted only if missing |
| `decision_facts` | Decision | Declaration id and version, `decided_at`, policy version, rule set, the draw's `segment`, `rate` and `selected`, the baseline and final channel and control type, the basis layer, and the `index_version` the rows were derived with |
| `decision_rule_hits` | Rule hit | Rule id and version, recommended channel and control type, `mandatory`. Hits outside the policy's vocabulary are included |
| `decision_signal_scores` | Score received, signal the policy expected and did not get, or plugin call that gave neither | Plugin id, signal, score (none when not received), the plugin call's status (none when it was not called), and `threshold_met`: whether the score meets at least one of the decision's policy's thresholds on that signal |

Foreign keys tie each fact to its decision and its rule set, and each rule hit and signal score
to its fact. Every row follows from the stored decision and its policy's signal thresholds through
one pure function, `index_rows`, which reads only the stored fields it uses. The live writer,
verification and `portorium index backfill` call it; migration 0004 carries a frozen copy that
backfills decisions stored before the index existed, and a test checks that both give the same
rows. The derivation is versioned (`index_version`, today 1): a later change adds a version, and
each decision keeps verifying against the version it was indexed with. Indexes serve the queries
statistics make: facts by `decided_at`, by segment and by declaration, selected facts by
declaration (a partial index), hits by rule version, scores by signal.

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
clean. Inspections arrive with 0.2's P2, which supplies the latest inspected version of each
declaration through a typed parameter; the query keeps at most one per declaration.

### Amendments after a control channel

`amended_after_control(session, as_of)` lists the declarations that have a version decided after
an earlier version received a control channel (any channel but its policy's default), with the
first such version and the latest one after it: their channels, segments and selection. An
amendment into a segment with a lower rate can unselect the new version, and one that changes
what a rule tests can avoid it; statistics are protected by the rule above, and this list lets an
analyst see where it happens. It detects; it changes nothing.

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
  (below). Separation of duties is checked on identity, not on role. Refused requests are logged.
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
- **Limits.** No rate limiting and no circuit breaker around plugins; a slow plugin delays each
  decision up to its timeout; every write takes one lock on the audit head, which serialises
  writes; the interactive documentation is open in development mode.
- **Errors.** Responses carry a stable code and message, never exception text.

See `SECURITY.md` for reporting and the operator hardening checklist.

### Roles and permissions

The table is `src/portorium/auth/permissions.py`. A delegated token carries at most the permissions
in the last column, and never more than its user's roles grant.

| Permission | integrator | verifier | rule_author | rule_approver | risk_admin | auditor | delegated |
|---|---|---|---|---|---|---|---|
| `decisions:create` | ✓ | | | | | | |
| `decisions:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `decisions:inspect` | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `decisions:verify` | | | | | ✓ | ✓ | |
| `rules:read` | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `rules:write` | | | ✓ | | | | |
| `rules:approve` | | | | ✓ | | | |
| `rules:pause` | | | | ✓ | ✓ | | |
| `policies:read` | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `policies:write` | | | | | ✓ | | |
| `policies:approve` | | | | | ✓ | | |
| `outcomes:read` (reads the finding taxonomy) | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `taxonomy:write` | | | | | ✓ | | |
| `taxonomy:approve` | | | | | ✓ | | |
| `settings:read` (reads the deployment settings) | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `settings:manage` | | | | | ✓ | | |
| `settings:approve` | | | | | ✓ | | |
| `plugins:read` | | ✓ | ✓ | ✓ | ✓ | ✓ | |
| `plugins:manage` | | | | | ✓ | | |
| `plugins:use` | | ✓ | ✓ | ✓ | ✓ | | |
| `audit:read` | | | | | ✓ | ✓ | |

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
    POLICY_VERSION ||--o{ DECISION : "decided under"
    RULE_VERSION }o--o{ DECISION : "evaluated in"
    DECISION ||--|| DECISION_FACT : "indexed as"
    RULE_SET ||--o{ DECISION_FACT : "evaluated"
    DECISION_FACT ||--o{ DECISION_RULE_HIT : "hit by"
    DECISION_FACT ||--o{ DECISION_SIGNAL_SCORE : "scored by"
```

## Deployment

- One container image for the API; PostgreSQL as the only stateful dependency.
- `compose.yaml` is an evaluation stack with development sign-in. It is not a production deployment.
- Production runs behind TLS, with the administration's identity provider, its own signing key and
  sampling seed, and a plugin host allowlist. A Helm chart is planned.
- Plugins are deployed and scaled separately from the core.

## What is deliberately not here yet

Inspection outcomes and the learning loop, a web console, connectors, and asynchronous signals.
`ROADMAP.md` lists them in order. `docs/migration/feature-review.md` explains what was carried over
from the prototype this project grew out of, and what was left behind.

## Decision records

Choices with lasting consequences are recorded under [`adr/`](adr/).
