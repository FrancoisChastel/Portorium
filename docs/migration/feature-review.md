# Feature review: from the prototype to Portorium

Portorium grew out of a prototype and a set of concept documents. This review records what the
prototype contained, what was carried into Portorium, what was left for later or for plugins, and
which open questions the concept documents left behind.

It is written for contributors who wonder why something exists in the core, why something does not,
or where a capability they expect is meant to live.

## Contents

- [A. What the prototype is, and is not](#a-what-the-prototype-is-and-is-not)
- [B. Feature areas and where they go](#b-feature-areas-and-where-they-go)
- [C. Plugin candidates and what they need from the contract](#c-plugin-candidates-and-what-they-need-from-the-contract)
- [D. Decisions that resolve contradictions in the concept documents](#d-decisions-that-resolve-contradictions-in-the-concept-documents)
- [E. Gaps the concept documents leave open](#e-gaps-the-concept-documents-leave-open)

## A. What the prototype is, and is not

**What it is.** The prototype is a browser application built to demonstrate a concept for customs
risk management: four risk layers (rules, a supervised score, an anomaly score and a random
sample) composed into one channel decision, with screens for the people who work with it. It has
four areas:

- a console for the verifier who inspects a declaration;
- a central risk office for the analysts who write rules and monitor the system;
- a cockpit for an office director;
- an outlook page for executives.

It runs on synthetic declarations, and it was good enough to show the whole loop on screen: a
declaration is routed, a verifier inspects it and records findings, and the findings feed rule
statistics.

**What is real in it.** Some of its logic is sound and reusable:

- a rule expression language with an evaluator and a feature catalogue;
- the decision cascade that composes the layers instead of averaging them;
- a deterministic random sampler;
- rule analytics: overlap, redundancy between pairs of rules, pruning bands, merging two rules,
  and the arithmetic of a sandbox replay;
- a two-level taxonomy of inspection findings and the logic around capturing them;
- documentary checks that use a language model with a heuristic fallback;
- peer statistics on entities and on comparable declaration lines.

**What it is not.**

- It has no server and no database. All state lives in the browser.
- It does not store decisions. A decision is recomputed each time it is shown, so "replay" re-runs
  the current code on the current data.
- Its routing engine does not read the rules that users write. It evaluates a fixed set of built-in
  rules and does not filter them by status, so the rule screens and the engine are not connected.
- Its configuration screens (layer settings, sampling rates) are not read by the engine either.
- Its supervised and anomaly scores are hand-written formulas, not models.
- It has no real authentication. Roles only change what the navigation shows.
- Its audit trail is a list in the browser, with no protection against alteration.
- It has no automated tests.
- It contains content specific to one jurisdiction in places: sample questions, an office list, a
  certificate rule and currency assumptions written into the code.

The **concept documents** describe the target platform: principles, architecture, rule lifecycle,
governance of models, integrity measures and a roadmap. They describe the prototype as a
demonstration, not a production system. They are the source of Portorium's principles, and also of
the contradictions and gaps listed in sections D and E.

**What Portorium 0.1 does with this.** It rebuilds the decision core as a tested API service with a
database, real authentication and a stored, verifiable record of every decision. It takes the ideas
and the proven logic, not the code. Everything analytical or conversational becomes a plugin behind
a versioned contract. There is no user interface yet.

## B. Feature areas and where they go

**State in the prototype:**

- *Real logic*: working logic that does what it claims, even if it ran on synthetic data.
- *Screen over mock data*: a user interface whose numbers come from fixed or generated data.
- *Mock*: a placeholder formula or canned data standing in for the real thing.

**Destination in Portorium:**

- *Core 0.1*: in the first version.
- *Core later*: belongs in the core; planned in [`ROADMAP.md`](../../ROADMAP.md).
- *Plugin*: a separate service behind the plugin contract.
- *Not migrated*: dropped, or replaced by something else.

### Decision engine

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| Rule expression language (`comparison`, `all_of`, `any_of`, `not`, `rule_ref`) | Real logic | Core 0.1 | Same five node types and ten operators. Portorium adds an operator-by-type matrix, strict value types, limits on depth and size, and a `rule_ref` that does not fire when its target is absent. See [rule-language.md](../rule-language.md). |
| Rule evaluator | Real logic | Core 0.1 | Rewritten as a pure function. It fails closed on missing data and reports the values that made a rule fire. |
| Feature catalogue | Real logic, with inconsistencies | Core 0.1 | Rebuilt with 29 features. Tariff features now all describe the dominant line; in the prototype some read the first line and one the dominant chapter. Currency-specific names were removed. |
| Custom aggregations over lines, exposed as rule features | Real logic | Core later | 0.1 has a fixed set of `aggregated.*` features. User-defined aggregations need versioning so that decisions stay reproducible. |
| Decision cascade (strictest channel first, rules before scores at the same level) | Real logic, with thresholds written in code | Core 0.1 | The order is kept. Channels, control types, thresholds and the outcome of a random selection moved into the policy document. See [decision-policy.md](../decision-policy.md). |
| Selecting which rules apply | Mock (a fixed rule set, no status filter) | Core 0.1 | Only active versions, inside their validity window, in scope for the declaration's office and flow. |
| Supervised risk score | Mock (a hand-tuned formula) | Plugin | A signal provider. The core never contains a model. |
| Anomaly score and clusters | Mock (a formula on a few fixed medians) | Plugin | A signal provider. Cluster management belongs to the plugin. |
| Random sampler | Real logic, with rates written in code and an unkeyed hash | Core 0.1 | Now an HMAC of the declaration identifier with a secret seed. Rates and segments are in the policy. |
| Random calibration screen | Screen not connected to the engine | Core 0.1 for the rates, core later for the analytics | Rates are policy data and change through approval. Hit-rate and lift analytics need inspection outcomes. |
| Layer switches and target shares | Screen not connected to the engine | Not migrated | A signal source is switched by enabling or disabling its plugin, with a reason, in the audit log. Switching off a whole layer or the random sample is deliberately not offered. |
| Decision record | Mock (recomputed, never stored) | Core 0.1 | Stored with the declaration snapshot, rule versions, signals, policy version and seed identifier. Idempotent per declaration version. |
| Decision replay for audit | Screen that re-runs current code | Core 0.1 | `POST /v1/decisions/{id}/verify` re-runs the engine on the stored inputs and reports whether the stored result is reproduced. |
| Plain-language rationale sentence | Real logic | Not migrated | The decision stores structured reasons (basis, rule hits with triggers, random draw). Wording them is left to a user interface. |

### Rules and their governance

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| Rule metadata (title, hypothesis, validity, recommendation, mandatory flag, tags) | Real logic | Core 0.1 | A hypothesis is required. A non-mandatory rule must have an end date. Office and flow scopes and a legal-basis field were added. |
| Rule versioning and lifecycle | Screen; no separation of duties | Core 0.1 | Seven statuses, immutable published versions, and an approver who is not the author. Enforced in the API. |
| Rule editor (tree editor, field picker, lifecycle stepper) | Screen | Core later | Arrives with the web console. The API already exposes what an editor needs, including the feature catalogue. |
| Verification steps and variable flags attached to a rule | Real logic | Core later | They guide the verifier, so they come with the verifier workflow. |
| AI-assisted rule drafting from a description | Real logic; needs a language model | Plugin | An assistant proposes an expression. The author saves it under their own identity, and it goes through review like any draft. |
| AI-assisted drafting of aggregations, verification steps and notes | Real logic; needs a language model | Plugin | Same pattern. |
| Sandbox replay of a draft rule (matches, selectivity, newly flagged, false-positive estimate, workload) | Real logic on mock declarations; the time breakdown was mock | Core later | Needs a store of past declarations and outcomes. The stored decision snapshots are the starting point. |
| Coverage estimate and overlap warning | Real logic on mock data | Core later | |
| Pair diagnostics, pruning bands, pruning queue | Real logic on mock data | Core later | Efficiency must be read against the random control group, which needs outcomes. |
| Merging two rules into one draft | Real logic | Core later | |
| Rule performance scorecards | Real logic on mock outcomes | Core later | Needs outcomes. |
| Rule proposals from an office director | Screen (free text, never became a rule) | Core later | Not designed yet. |

### Verifier workflow

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| Worklist, as a list and as a board | Screen over mock data; the classification logic is real | Core later | Arrives with the web console and outcome capture. |
| Declaration view with inline corrections and line editing | Screen with real logic embedded | Core later | The logic has to be separated from the screen first. |
| Pre-control pipeline that runs checks before the verifier opens a declaration | Real orchestration; two of four steps unimplemented | Plugin | Each check is a signal provider. Checks that take minutes need asynchronous signals, which contract version 1 does not have. |
| Automatic findings derived from signals | Real mapping logic; amounts are heuristics | Core later | Needs the findings model, and signals that can carry a structured finding. |
| Structured capture of findings | Real logic | Core later | Planned with inspection outcomes. |
| Finding taxonomy (10 categories, 69 types, metadata per type) | Real reference data | Core later | Kept as versioned data, not code. |
| AI assistance that maps a verifier's free text to finding types | Real logic; needs a language model | Plugin | An assistant. |
| Verification checklist built from rule steps and signals | Real logic | Core later | |
| Sign-off and derivation of the overall result | Real logic | Core later | |
| Comparable lines and value flags | Real heuristics on mock data | Plugin | A valuation signal provider owns reference prices and peer statistics. |
| Intelligence notes (matching by expression, ranking, attestation, feedback, editor) | Real logic on mock notes | Core later | Notes reuse the rule expression language to say which declarations they cover. |
| Identity analytics and scanner images | Mock | Not migrated | Would come from connectors or signal providers. |
| Hand-off of a control to another verifier | Real logic | Core later | With allocation. |

### Documentary control and classification

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| Document consistency checks (declaration against documents, documents against each other) | Real logic; the document text was fixed sample text and files were never parsed | Plugin | A signal provider with its own extraction. See section C. |
| Heuristic fallback when no language model is available | Real logic, with a few jurisdiction-specific assumptions | Plugin | Stays inside the plugin. Jurisdiction-specific rules are that plugin's configuration. |
| Check that a line's description matches its tariff code | Real logic; needs a language model | Plugin | A signal provider. |
| Language-model client supporting several providers | Real logic | Not migrated | The core has no language-model dependency. Each plugin owns its model access. |

### Conversational services

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| LegalGPT: questions answered from customs law, with citations | A separate service, embedded as a component | Plugin | An assistant. The legal corpus is the plugin's concern. |
| DataGPT: questions answered from customs data, with charts | A separate service, embedded as a component | Plugin | An assistant. It reads its own analytical store. |
| Context passed to the assistants | Real, minimal: the identifier of the declaration on screen | Core 0.1, in part | Replaced by delegated tokens: the assistant knows who the user is and can read decisions, rules and policies on their behalf. |
| Read-only context interface for assistants (declaration, decision, findings, entities, notes) | Real schemas; nothing called the interface | Core 0.1, in part | Decisions, rules and policies are readable through the core API. Findings, entities and notes do not exist in the core yet. |
| In-house chat components and an investigation chat with canned answers | Mock, unused | Not migrated | |

### Monitoring and management

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| Entity analysis (per importer, declarant, exporter, origin, tariff chapter) with peer comparison | Real statistics on mock data | Core later, or a plugin | Depends on where history is kept. Undecided. |
| System health (confusion matrix, precision and recall, lift against the random sample, channel-mix drift) | Real logic on mock outcomes | Core later | Needs outcomes. |
| Model registry | Mock | Not migrated | Each plugin call records the plugin version and the model version on the decision. Model governance belongs to the scoring plugins. |
| Monitoring dashboards and widgets | Aggregation is real; inputs are mock | Core later | Built on stored decisions and outcomes. |
| Risk operations view (pulse, selectivity, detection, watchlists) | Mixed: confidence intervals and lift are real, the rest synthetic | Core later | |
| Anomaly heatmap and cluster cards | Mock | Plugin | With the anomaly-detection plugin. |
| Director cockpit and office risk pulse | Real aggregation on mock data, with some fixed numbers | Core later | |
| Verifier allocation (eligibility, cooling-off, fit score) | Real logic on mock data, not connected to the worklist | Core later | |
| Executive outlook | Mostly mock | Core later | |
| Global search | Real, over mock data | Not migrated | A console feature. |

### Cross-cutting

| Feature area | State in the prototype | Destination | Notes |
|---|---|---|---|
| Authentication | No real authentication | Core 0.1 | OpenID Connect bearer tokens, with a development mode for evaluation. |
| Roles and permissions | Mock (navigation only) | Core 0.1 | Six roles mapped to permissions, enforced in the API on every route. |
| Separation of duties | None | Core 0.1 | Checked on identity for rules and policies. |
| Audit trail | Real persistence in the browser; not tamper-evident | Core 0.1 | Hash-chained, append-only, written in the same transaction as each change. |
| Persistence | Browser storage | Core 0.1 | PostgreSQL, with migrations. |
| Tests | None | Core 0.1 | Test-first, with a coverage gate in continuous integration. |
| Translations | None; some content in specific languages | Core later | The core holds no user-facing text in a specific language. Translation is a console concern. |

## C. Plugin candidates and what they need from the contract

Portorium's plugin contract, version 1, is described in [plugins.md](../plugins.md). It has three
kinds of plugin. This section lists the candidates that came out of the prototype and what each one
needs from a common contract, including what version 1 does not give yet.

### What every plugin gets in version 1

- **Registration by manifest**: identifier, version, kind, base URL, declared signals, timeout,
  health path. A plugin starts disabled and is enabled explicitly.
- **Identity without a shared secret**: the core signs short-lived tokens bound to one plugin and
  publishes its public key.
- **Recorded behaviour**: every call to a signal provider is recorded on the decision with its
  status, duration, plugin version and model version.
- **Isolation of failure**: a plugin that fails never fails a decision.

### Assistants

| Candidate | What it does | What it needs | Status in version 1 |
|---|---|---|---|
| DataGPT | Answers questions about customs data, with tables and charts | The user's identity and roles; the decision the user is looking at; an analytical store of declarations, decisions and outcomes | Identity and decision context: yes, through a delegated read-only token. The analytical store is outside the core. |
| LegalGPT | Answers legal questions with citations | The user's identity and roles; the context of the question (a decision now, a finding later); its own legal corpus | Identity and decision context: yes. Finding context: not yet, findings are not in the core. |
| Drafting assistants (rules, aggregations, notes, finding types) | Turn a description into a draft | The feature catalogue and existing rules to read; a way to hand a draft back to the user | Reading: yes. A delegated token cannot write, by design: the user saves the draft under their own identity. |

Common needs that version 1 leaves open:

- **A shared conversation protocol.** Both services stream events (progress, text, citations,
  artefacts) in similar but different formats. Version 1 fixes identity and context only.
- **Context beyond decisions.** Findings, entities and intelligence notes are not in the core.
- **A user-interface extension point.** There is no console to embed an assistant in.

### Signal providers

| Candidate | What it does | What it needs | Status in version 1 |
|---|---|---|---|
| Machine-learning scorers (supervised, anomaly detection) | Score a declaration | The declaration; their own feature store and history; inspection outcomes to train on | The declaration: yes. Outcomes: not yet. |
| Documentary control | Reads the attached documents and checks them against the declaration and each other | The declaration; the documents; minutes rather than seconds | The declaration: yes. Since 0.2 it lists its documents, each with a reference to the file, and the plugin fetches the files from the declaration system. Late results cannot yet update a decision. |
| HS classification check | Compares each line's description with its tariff code | Line descriptions and codes; a nomenclature | Yes. The nomenclature is the plugin's own data. |
| Valuation check | Compares declared values with reference prices and peers | Line values, quantities, units, weights and origins; reference prices and history | The declaration fields: yes. References and history are the plugin's own data. |

Common needs:

- **One score per signal, per declaration.** A signal is a number between 0 and 1 with a summary and
  explanations. A result about one line has to be expressed as a declaration-level score, with the
  line named in the explanation.
- **Thresholds live in the policy.** A plugin does not choose a channel. The policy says which score
  warrants which outcome, and a rule hit at the same channel takes precedence.
- **Open in version 1:** asynchronous signals, structured findings as output, signals usable as rule
  features, and a feed of inspection outcomes for training.

### Connectors

| Candidate | What it does | What it needs | Status in version 1 |
|---|---|---|---|
| Declaration-system connectors | Translate each lodged declaration into the canonical model, ask for a decision, and return it | A canonical declaration model; an idempotent decision call; a service identity; a defined behaviour for amendments | Yes: `POST /v1/decisions` is idempotent per declaration version, an amendment carries a higher version, and the connector signs in with the `integrator` role. |

Open in version 1: cancellation of a declaration, delivery of a decision that changes after the
fact, and the files of attached documents (the declaration lists the documents since 0.2).

## D. Decisions that resolve contradictions in the concept documents

The concept documents were written over time and disagree with each other in places. Portorium had
to choose. Each choice below is implemented in 0.1.

### Channels and control types come from the policy

*The contradiction.* The documents call channels and control types configurable, yet list them
differently from one document to the next: three channels in some, four in another; control types
with or without "none", "deferred" and "mixed". The prototype fixed three channels and four control
types in code.

*The decision.* The core has no list of channels or control types. A policy document defines both,
each ordered from least to most strict, and everything else refers to that vocabulary: rules
recommend a channel and a control type from it, thresholds point into it, and the default outcome
is the first of each list. A rule cannot be submitted with a value the active policy does not
define, and a policy cannot be approved if an active rule would be left pointing outside it.

### One author and one distinct approver

*The contradiction.* The documents require "two-person approval" for publishing a rule and for
changing the policy. In some places this reads as an author plus one approver, in others as two
approvers in addition to the author. The prototype had no separation of duties.

*The decision.* A rule version or a policy needs one author and one approver, and they must be
different people. The check is on identity, not on role: the person who created or submitted a rule
version cannot approve it, and the person who created a policy cannot approve it, whatever roles
they hold. A larger or configurable quorum is on the roadmap.

### Pausing is an emergency lever, resuming is an approval

*The contradiction.* One document says a rule can be paused without approval and that resuming
requires approval. Another describes re-enabling a rule with nothing more than a reason.

*The decision.* Pausing an active rule takes one person with the pause permission and a reason. It
only ever reduces what the system does, so it must be fast. Resuming puts a rule back into effect,
so it is treated like an approval: it needs an approver who is neither the author nor the submitter
of that version.

### Also settled

- **Rule statuses.** The documents list eleven, six or five states depending on the document.
  Portorium has seven: draft, in review, rejected, active, paused, superseded, retired. Sandbox
  simulation and expiry are not statuses.
- **Scores in the first policy.** The documents' first-phase policy uses score thresholds while
  their first phase has no scoring model. In Portorium a threshold is policy data: a policy with no
  thresholds is valid, and thresholds are added when a plugin supplies the signal.
- **What a random selection gives.** The documents say a selected declaration gets "whatever
  sampling demands". The policy now states the channel and control type of a selection.

### Not resolved yet

These contradictions concern features that are not in 0.1. They will be settled when the features
are designed: confidentiality tiers and statuses of intelligence notes, the values of an inspection
result, the kinds of entity, the names of roles outside the six that 0.1 defines, and the latency
target for a decision.

## E. Gaps the concept documents leave open

The concept documents leave a number of questions unanswered that a production system has to
answer. The list below keeps a stable numbering so that other documents can refer to a gap.

Status in 0.1: **Addressed** means 0.1 gives an answer. **Partly** means it answers some of the
question. **Open** means it does not.

| No. | Gap | Status in 0.1 | What 0.1 does, and what remains |
|---|---|---|---|
| G1 | **Inbound declaration contract.** No schema or mapping for declarations; no handling of amendments, idempotency or ordering. | Addressed | A canonical declaration model; `POST /v1/decisions` is idempotent per declaration version; an amendment is a higher version; conflicting content under the same version is refused. Remaining: cancellations, ordering guarantees, the connectors themselves. |
| G2 | **Outbound decision contract.** No contract towards the declaration system; undefined behaviour when a late signal would change a decision already sent. | Partly | The decision is the response to the connector's call. Remaining: pushing a decision, and re-evaluation after a late signal. |
| G3 | **Failure behaviour.** No defined behaviour when the decision service or a scoring layer is down. | Partly | A plugin that fails or times out never fails a decision, and the decision records it. Without an active policy, decisions are refused with a specific error. Remaining: what a declaration system should do when the core itself is unreachable. |
| G4 | **Rule grammar.** No formal grammar, type system or field catalogue for rules. | Addressed | A typed expression language, an operator-by-type matrix, a feature catalogue, validation and limits. See [rule-language.md](../rule-language.md). |
| G5 | **Decision persistence and replay.** Decisions were to be reproducible, but the inputs to store were incomplete: feature definitions, reference data and code version were missing. | Addressed for 0.1's inputs | A decision stores the declaration snapshot, the rule versions evaluated, the signals, the policy version, the seed identifier and the engine version, and can be verified. Features are pure functions of the snapshot. Remaining: versioning of reference data and warehouse indicators once they become rule inputs. |
| G6 | **Policy format.** The composition policy was called a versioned artefact but had no format, and the outcome of a random selection was undefined. | Addressed | A policy document with a defined format, versioned and approved. See [decision-policy.md](../decision-policy.md). |
| G7 | **Random sampler and allocation.** No seed scheme or stratification design; allocation given only as constraints. | Partly | The sampler is defined: a keyed hash with a secret seed, a public seed identifier, segments and per-segment rates. Remaining: a minimum-sample floor per segment, and verifier allocation. |
| G8 | **Platform API.** No main API specification, service-to-service authentication or rate limits. | Partly | A versioned HTTP API with one response envelope and stable error codes; platform-signed tokens between the core and plugins; a request size limit. Remaining: rate limiting, callbacks for asynchronous results. |
| G9 | **Infrastructure.** No choice of database, event bus, model serving or model registry. | Partly | PostgreSQL for the core. The core has no event bus and serves no model. Remaining: guidance for the components that plugins need. |
| G10 | **Audit tamper-evidence.** The audit log was append-only by intent only. | Addressed | A hash-chained log written in the same transaction as each change, verifiable, with a database trigger that refuses updates and deletes on PostgreSQL. Remaining: anchoring the chain outside the database, and a retention policy. |
| G11 | **Security basics.** Key management, secrets, transport encryption and a threat model were unspecified. | Partly | Pinned token algorithms, a platform signing key, a secret sampling seed, a plugin host allowlist, validated settings and a published security model in [`SECURITY.md`](../../SECURITY.md). Remaining: a written threat model, key rotation, guidance on encryption at rest. |
| G12 | **Deployment model.** Tenancy, on-premises operation and model hosting were left open. | Partly | One container image and PostgreSQL, which an administration can host itself. The core calls no external model. Remaining: tenancy, a production deployment guide, high availability. |
| G13 | **Plugin model.** No extension model beyond a few named extension points: no lifecycle, versioning or permissions for third-party extensions. | Addressed | Contract version 1: manifest, registry with explicit enabling, the signal protocol, service and delegated tokens, versioning rules. See [plugins.md](../plugins.md). Remaining: asynchronous signals, events, structured findings, a user-interface extension point. |
| G14 | **Permissions matrix.** Not provided; role names inconsistent. | Addressed | Six roles and a fixed role-to-permission table, enforced in the API. Remaining: scoping a role to an office, a configurable approval quorum. |
| G15 | **Personal-data compliance.** Nothing on the law that applies to monitoring staff performance, or on erasure against append-only stores. | Open | 0.1 has no performance scoring. The question returns with outcomes and allocation. |
| G16 | **Missing contracts.** Workforce data, post-clearance audit, valuation, classification, external alerts, the analytical data feed, exchange rates. | Partly | Valuation and classification fit the signal-provider contract. The others are open. |
| G17 | **Missing design detail.** Offline work, translations, notifications, fairness thresholds, cost weights, throughput targets, high availability, testing strategy. | Partly | The testing strategy is set: tests first, unit and API levels, a coverage gate. The rest is open. |
| G18 | **Data warehouse.** Declared out of scope, although reference data, training labels and the data assistant depend on it. | Open | Still outside the core. The stored decisions are the first data the core can feed to one. |

The five gaps that shaped 0.1 most are G1 (the declaration contract), G4 (the rule grammar), G5
(decision persistence and replay), G10 (audit tamper-evidence) and G13 (the plugin model). Without
an answer to each of them there is no core to build on.
