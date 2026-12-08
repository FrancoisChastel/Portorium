# Roadmap

This is the intended direction, not a commitment. Order and scope will change with feedback from
administrations and contributors. Each item links back to a design rule in `CLAUDE.md` or a gap
listed in `docs/migration/feature-review.md`.

## 0.1 — the decision core (current)

- Canonical declaration model
- Rule expression language, feature catalogue and evaluator
- Rule lifecycle with author/approver separation
- Decision policy as versioned, approved data
- Secret-seeded random control group
- Stored, idempotent, replayable decisions
- Hash-chained audit log
- OIDC sign-in and role permissions
- Plugin registry, signal-provider protocol, delegated tokens for assistants
- Reference signal-provider plugin

## 0.2 — closing the learning loop

The core can decide but cannot yet learn from what inspections find.

- Inspection outcomes and structured findings, with a versioned finding taxonomy aligned on WCO
  categories
- Rule performance against the random control group: selectivity, efficiency, lift with confidence
  intervals
- Rule sandbox: replay a draft rule over past declarations before it is submitted
- Rule overlap, redundancy and pruning suggestions
- Aggregations over lines inside rules, built so they can later become shared catalogue entries
  (ADR 0008)
- Plugin signals as rule features, with the signal's provenance recorded
- Assistant protocol: one streaming event format shared by every assistant plugin
- Adapters and manifests for the first ecosystem plugins (see `docs/plugins.md`)
- A web console for these features: decisions, outcome capture, rule performance, the sandbox,
  plugins and assistants (ADR 0010)

## 0.3 — operating it

- More of the console: verifier worklist, visual rule workshop, policy editor and audit browser
- Declaration-system connectors, starting with ASYCUDA World
- Helm chart and a production deployment guide
- Intelligence notes that brief the verifier at inspection time
- Verifier allocation with cooling-off and four-eyes constraints
- Configurable approval quorum and per-office scoping of permissions

## Later

- Supervised and unsupervised scoring plugins, with model registration, drift monitoring and
  promotion under the same approval rules as policies
- Rule suggestions drawn from anomaly clusters, always as drafts for a human to review
- Monitoring and management dashboards built on stored decisions and outcomes
- Post-clearance audit and contestation outcomes feeding rule performance
- Per-country tenants that share code but not data
- Translations of the console

## Not planned

- A blended risk score. Signals are composed, not averaged.
- Automatic publication of rules or policies by a model or an agent.
- Any feature that lets a role exempt a trader, an office or a declaration from random sampling
  outside the published policy.
