# Portorium

**Open-source risk management for customs.** Portorium decides which declarations to control, and
can show exactly why.

[![CI](https://github.com/FrancoisChastel/Portorium/actions/workflows/ci.yml/badge.svg)](https://github.com/FrancoisChastel/Portorium/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

> **Status: 0.1, alpha.** The decision core works and is tested. The API and the plugin contract may
> still change before 1.0, the web console has only its first screens, and Portorium has not been
> deployed in production. See [ROADMAP.md](ROADMAP.md).

*Portorium* was the customs duty of ancient Rome.

## What it does

A declaration system sends each declaration to Portorium and gets back a **channel** (for example
green, orange or red) and a **control type** (documentary, scanner, physical). The **reasons**
(which rule fired on which values, which signals counted, whether the random control group selected
it) are stored with the decision and shown to the officers and auditors allowed to inspect it, not
to the system that submitted the declaration.

The decision is composed from independent layers:

- **Rules** written by risk analysts in a small, reviewable expression language.
- **Signals** from plugins: machine-learning scores, documentary control, classification or
  valuation checks.
- **A random control group**, drawn for every declaration, that no rule or person can influence.

## Why it is built this way

| Principle | What it means in practice |
|---|---|
| Compose, never average | A confident rule hit is never diluted by a weak statistical score. Every decision names the layer that determined it. |
| Reproducible decisions | Each decision stores the declaration, the rule versions, the signals, the policy version and the seed identifier. Any past decision can be recomputed and checked, and its stored row is compared with hashes written to the audit log when it was taken. |
| A true random control group | Selection uses a keyed hash of the declaration id and a secret seed: reproducible for an auditor, unpredictable for a trader, stable across amendments. |
| Rules are hypotheses | A rule has an author, a stated hypothesis and a validity window. It takes effect only when someone else approves it, and a published version never changes. |
| Policy as data | Channels, control types, thresholds and sampling rates live in a versioned, approved policy document. Nothing country-specific is in the code. |
| Tamper-evident audit | Every change is written to a hash-chained, append-only log in the same transaction as the change. The chain shows tampering by anyone short of a database owner; [SECURITY.md](SECURITY.md) states the limit. |
| AI advises | Plugins score and explain. They cannot publish a rule or decide a channel, and a plugin that fails never blocks a decision. |

## How a decision is made

```mermaid
flowchart TD
    D[Declaration] --> R[Evaluate effective rules]
    D --> S[Call signal providers in parallel]
    D --> X[Random draw from id + secret seed]
    R --> P{Decision policy}
    S --> P
    P --> B[Baseline outcome<br/>strictest channel that anything calls for;<br/>rules before signals at the same channel]
    B --> O[Final outcome]
    X -- selected: raise to the sampling channel --> O
    O --> ST[(Stored with everything<br/>needed to reproduce it)]
```

## Quick start

You need Docker. This starts PostgreSQL and the API with development sign-in.

```bash
git clone https://github.com/FrancoisChastel/Portorium.git
cd Portorium
cp .env.example .env        # then set the secrets as the comments in the file explain
docker compose up --build -d --wait
curl http://localhost:8000/health
```

Then run the walk-through. It plays an administrator who drafts a policy, a second administrator
who approves it, an analyst who writes a rule and an approver who publishes it. A connector then
sends a declaration and receives its channel, an officer reads the reasons behind the decision, and
an auditor verifies that the decision can be reproduced and that the audit log is intact.

```bash
python3 examples/quickstart.py
```

Interactive API documentation is served at <http://localhost:8000/docs> (development only; it is
switched off in production).

### Without Docker

```bash
uv sync
cp .env.example .env        # set the secrets; the default database is a local SQLite file
set -a; source .env; set +a
uv run portorium db upgrade
uv run portorium serve
```

## Console (development)

The web console lives in [`console/`](console/) and is served by the API under `/console/`. Its
first screens show the findings list and let administrators review and approve its versions. To
run it locally, without Docker (you need uv, Node 22 or later, `openssl` and `curl`):

```bash
make dev        # API on 127.0.0.1:18080, console on http://127.0.0.1:5174/console/
make dev-reset  # start again from scratch
```

`make dev` keeps generated secrets, a signing key and an SQLite database in `.dev/`, seeds the
example findings list with a draft to review, and offers a development sign-in as one of five
fictional people. That sign-in hands out any role without a password, so it needs an explicit
`PORTORIUM_DEV_SIGN_IN=true`, which only `make dev` sets and production refuses. The Docker image
serves the built console too. See [console/README.md](console/README.md).

## A rule

```json
{
  "title": "New importer, low-value footwear",
  "hypothesis": "Importers registered for under a year under-declare footwear value.",
  "channel": "orange",
  "control_type": "documentary",
  "valid_from": "2026-01-01T00:00:00Z",
  "valid_until": "2026-07-01T00:00:00Z",
  "expression": {
    "type": "all_of",
    "children": [
      { "type": "comparison", "field": "hs.chapter", "op": "equals", "value": "64" },
      { "type": "comparison", "field": "importer.age_months", "op": "less_than", "value": 12 },
      { "type": "comparison", "field": "derived.value_per_kg", "op": "less_than", "value": 25 }
    ]
  }
}
```

When it fires, the decision records which conditions matched and the values that made them match.
The language is described in [docs/rule-language.md](docs/rule-language.md).

## Plugins

The core is deliberately small. Analytical and conversational capabilities are plugins: separate
services, in any language, under any licence, that register a manifest and speak a versioned
contract.

| Kind | Examples | Role |
|---|---|---|
| Signal provider | ML scorers, documentary control, HS classification and valuation checks | Scores a declaration during a decision |
| Assistant | Legal research, data analysis | Used by officers, with a read-only token delegated by the core |
| Connector | ASYCUDA World and national declaration systems | Sends declarations in, takes decisions out |

A complete signal provider fits in one file:
[`examples/plugins/value_outlier`](examples/plugins/value_outlier). The contract is in
[docs/plugins.md](docs/plugins.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Components, decision flow, data model, security model |
| [docs/rule-language.md](docs/rule-language.md) | Expression language, operators, feature catalogue |
| [docs/decision-policy.md](docs/decision-policy.md) | Policy document, composition algorithm, random control group |
| [docs/plugins.md](docs/plugins.md) | Plugin contract version 1 |
| [docs/adr/](docs/adr/) | Architecture decision records |
| [docs/migration/feature-review.md](docs/migration/feature-review.md) | What was carried over from the prototype, and what was not |
| [ROADMAP.md](ROADMAP.md) | What comes next |

## API at a glance

| Area | Routes |
|---|---|
| Decisions | `POST /v1/decisions`, `GET /v1/decisions/{id}`, `POST /v1/decisions/{id}/verify` |
| Rules | `POST /v1/rules`, `.../versions/{v}/submit`, `approve`, `reject`, `pause`, `resume`, `retire`, `GET /v1/features` |
| Policies | `POST /v1/policies`, `POST /v1/policies/{version}/approve`, `GET /v1/policies/active` |
| Finding taxonomies | `POST /v1/taxonomies`, `POST /v1/taxonomies/{version}/approve`, `reject`, `GET /v1/taxonomies`, `GET /v1/taxonomies/active`, `GET /v1/taxonomies/{version}` |
| Console | `GET /v1/console/config` (public), `POST /v1/dev/sign-in` (only with `PORTORIUM_DEV_SIGN_IN=true` in development) |
| Plugins | `POST /v1/plugins`, `.../enable`, `.../disable`, `.../health`, `.../token` |
| Audit | `GET /v1/audit`, `GET /v1/audit/verify` |

Roles: `integrator`, `verifier`, `rule_author`, `rule_approver`, `risk_admin`, `auditor`.

## Development

```bash
uv sync
make check      # lint, format check, type-check, tests with an 80% coverage gate
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request, and [CLAUDE.md](CLAUDE.md)
if you work with an AI coding agent.

## Security

Report vulnerabilities privately; see [SECURITY.md](SECURITY.md). Please do not open a public issue.

## Licence

[AGPL-3.0-or-later](LICENSE). If you run a modified Portorium as a service, you must make your
changes available to its users. Plugins are separate works and may use any licence.
