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

## 0.2 — recording inspections well

The core can decide but cannot yet learn from what inspections find. 0.2 records it completely and
verifiably, with AI help, and measures rules against the random control group (plan:
`docs/plans/0.2-learning-loop.md`).

- A versioned findings list in English and French, starting from a WCO-aligned example whose
  references are marked "to verify"
- Inspections recorded during the work:
  - corrections that propose the proper finding;
  - automatic findings from AI services, confirmed or rejected;
  - text to finding through a plugin the core calls;
  - a finding form;
  - validate and close
- Signed, re-verifiable inspection reports in the administration's official language
- The declaration's attached documents, listed and checked off
- Settings: labels, inspection sections and a standard checklist per control type, languages
- An officer view that does not label random checks, a waiting list and "start next" (ADR 0013)
- A decision index, and rule and signal-threshold statistics against the control group, with a
  monitor of random-check inspection quality
- A web console for these features (ADR 0010)

## 0.3 — operating and analysing

- The officer's own performance view, with allocation (ADR 0012)
- Rule sandbox, overlap and pruning suggestions, merging rules into a draft
- Plugin signals and aggregations over lines as rule inputs (ADR 0008)
- A streaming protocol for assistants, and the legal and data assistants' adapters
- Stored files and photos as evidence, documentary control with automatic documentary findings, and
  scanner integration through the WCO Unified File Format
- More of the console: visual rule workshop, policy editor, audit browser
- Declaration-system connectors, starting with ASYCUDA World
- Helm chart and a production deployment guide
- Intelligence notes that brief the verifier at inspection time
- Verifier allocation with cooling-off, a random draw among eligible officers, and four-eyes
  constraints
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
