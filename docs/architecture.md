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
| `outcomes` | The finding taxonomy and its versions; see [outcomes.md](outcomes.md) |
| `configuration` | Deployment settings: languages, labels, inspection sections and checklists, and their versions; see [settings.md](settings.md) |
| `plugins` | Contract, registry, signal client, delegated tokens |
| `audit` | Hash-chained append-only log |
| `auth` | Token verification, roles and permissions, platform signing keys |

### The declaration's documents

A declaration can list the documents lodged with it, in `documents`: at most 200 entries, in the
order they were lodged, and never the same entry twice.

| Field | Rule |
|---|---|
| `kind` | `invoice`, `packing_list`, `transport_document`, `certificate_of_origin`, `licence` or `other`. The list is closed and international; a national form is `other` |
| `number` | As printed on the document, in any script: 1 to 64 characters, at least one of them visible |
| `date` | Optional, `YYYY-MM-DD`. It is read like the model's other dates (`registered_on`): a datetime at midnight (`2026-06-10T00:00:00Z`) or a Unix timestamp is also accepted, and stored as `YYYY-MM-DD` |
| `issuer` | Optional, 1 to 256 characters, under the same rule as `number` |
| `reference` | Optional. An absolute URI that identifies the file where the declaration system keeps it. See below |
| `sha256` | Optional. The SHA-256 of the file, 64 lowercase hexadecimal characters |

`number` and `issuer` may not contain control characters, zero-width characters (U+200B to U+200D,
U+2060, U+FEFF), bidirectional embeddings, overrides and isolates (U+202A to U+202E, U+2066 to
U+2069), or line and paragraph separators (U+2028, U+2029). The left-to-right and right-to-left
marks (U+200E, U+200F) are allowed, because right-to-left numbers need them.

**References.** A reference is stored for ever with the decision and sent to every signal provider,
so it must be a stable identifier of the file, never a capability URL such as a pre-signed or
tokenised link. It is refused when it contains a user name or password, a query string or a
fragment, even an empty one. Its scheme must be one of `PORTORIUM_DOCUMENT_REFERENCE_SCHEMES`
(`https,urn` by default). It is stored in normalised form, following the WHATWG URL Standard:

- the scheme and the host are lowercased, while the rest keeps its case;
- spaces and non-ASCII characters in the path are percent-encoded;
- `.` and `..` segments are removed;
- a default port (`:443` for `https`) is dropped;
- an empty path becomes `/` (`https://files.example` is stored as `https://files.example/`);
- tabs and newlines are removed, and so are leading and trailing spaces and control characters;
- an internationalised host is converted to punycode (`xn--...`);
- numeric host forms are rewritten (`https://0x7f.1/` is stored as `https://127.0.0.1/`).

Two references that normalise to the same string are the same reference. The 2048-character limit
applies to the normalised form, which is what is stored: percent-encoding can make it several times
longer than what was sent.

The accepted schemes are checked by `POST /v1/decisions`, not by the model. The model is pure and
has no settings, and it also reads stored snapshots, which must stay valid whatever a deployment
accepts later. The check is made only when a declaration version is decided for the first time:
resubmitting a version already decided returns the stored decision, even if the setting has since
been narrowed. A reference with another scheme gets 422 `invalid_request` with the path of the
field.

The core keeps what identifies each document, not the file, and never fetches a reference.
Connectors fill the list in. It is empty when the declaration system lists none. A snapshot stored
by 0.1 has no `documents` key: it reads as an empty list, so resubmitting such a declaration is not
a conflict, but the API returns the snapshot as it was stored, without the key. Documents are part
of the declaration's content: different documents, or the same documents in another order, under
the same version are a conflict, like any other change.

Stored files, officers' photos and documentary control are planned for 0.3.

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
    A->>D: decision + audit entry (one transaction)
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
6. **Persistence.** The decision and its audit entry are written in one transaction.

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
| Outcome, baseline, basis, rule hits with triggers | The rationale: an auditor sees all of it, an officer the rule hits and met thresholds |
| Engine version | Which code produced it |

`POST /v1/decisions/{id}/verify` makes two checks and reports every difference it finds:

- **Binding.** When a decision is written, hashes of its snapshot, result, evaluated rule versions
  and plugin calls go into its audit entry, with its outcome, policy version and seed identifier.
  The audit entries of a policy and of a rule version carry a hash of their content. Verification
  recomputes these from the stored rows. A row that was changed afterwards no longer matches, even
  when it was changed consistently with itself.
- **Replay.** The engine is run again on the stored inputs and must give the stored result. This
  needs the seed the decision was drawn with; when another seed is configured the answer is
  `seed_unavailable`, unless the binding check already found a difference.

### Who sees what

A decision has three views, and each caller gets exactly one of them:

| View | Contains | Needs | Who has it |
|---|---|---|---|
| **Officer** | Decision and declaration identifiers, declaration version, time, channel and control type; the **reasons**: each rule hit with its title and triggers, and each signal that met a threshold, with its service and score; the services whose call failed | `decisions:instruct` | officers (`verifier`) |
| **Full** | The summary, plus everything in the table above | `decisions:inspect` | rule authors, approvers, administrators, auditors |
| **Summary** | Decision and declaration identifiers, declaration version, channel, control type, policy version, time | `decisions:read` | a connector's `integrator` role |

The officer view takes precedence: a caller holding `decisions:instruct` gets it on every route
that returns a decision (creating, reading and listing), whatever other roles they hold. Otherwise
`decisions:inspect` gives the full view, and `decisions:read` alone the summary.

- **A connector** can submit any declaration it likes. It learns the outcome, not which rule fired
  or whether the random control group selected it.
- **An officer** learns what to check and why, but is not told whether a declaration was a random
  check ([ADR 0013](adr/0013-officer-view-not-labelled.md)). The officer view holds no baseline, basis,
  random draw, seed, evaluated rules or declaration snapshot, and no reason's recommended channel,
  control type, mandatory flag or threshold: a recommendation below the outcome would reveal that
  the draw raised it. A signal that met several thresholds is one reason. The reasons are computed
  from the stored result and its policy version, and a rule hit the policy does not define is left
  out.

The officer view hides the draw. It does not make random checks undetectable, and two exposures are
accepted and documented:

- **Inference from the outcome.** Under the composition algorithm a declaration reaches a stricter
  outcome only through a rule hit, a met threshold or the draw. An outcome stricter than its reasons
  would usually give is therefore a hint of a random check, and a controlled declaration shown with
  no reason is one. This cannot be closed without hiding the outcome, which the officer needs.
- **Other roles.** A person who also holds a role that can read rules or policies (`rule_author`,
  `rule_approver`, `risk_admin`, `auditor`), the audit log (`auditor`, `risk_admin`) or decision
  verification (`auditor`, `risk_admin`) can reconstruct the baseline: a reason's rule version
  gives its recommendation, the policy gives the random outcome, and the audit log records the
  baseline itself. Those roles need these reads, so code cannot close this. The control is account
  separation: officers have their own accounts, with only the `verifier` role. A token an officer
  delegates reaches no more than the officer: from a `verifier`-only account it cannot read rules,
  policies, the audit log or verification. `tests/api/test_officer_view.py` pins both.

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
  the audit log, to decisions, to published rule content, and to policy, taxonomy and settings
  documents. Neither stops a role that owns the tables: it can remove the triggers and rewrite the
  unkeyed chain consistently.
- **Limits.** No rate limiting and no circuit breaker around plugins; a slow plugin delays each
  decision up to its timeout; every write takes one lock on the audit head, which serialises
  writes; the interactive documentation is open in development mode.
- **Errors.** Responses carry a stable code and message, never exception text.

See `SECURITY.md` for reporting and the operator hardening checklist.

### Roles and permissions

The table is `src/portorium/auth/permissions.py`. A delegated token carries at most the permissions
in the last column, and never more than its user's roles grant. `decisions:instruct` takes
precedence over `decisions:inspect`, so a token delegated by an officer gets the officer view.

| Permission | integrator | verifier | rule_author | rule_approver | risk_admin | auditor | delegated |
|---|---|---|---|---|---|---|---|
| `decisions:create` | ✓ | | | | | | |
| `decisions:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `decisions:inspect` (full view) | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `decisions:instruct` (officer view) | | ✓ | | | | | ✓ |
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
    POLICY_VERSION ||--o{ DECISION : "decided under"
    RULE_VERSION }o--o{ DECISION : "evaluated in"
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
