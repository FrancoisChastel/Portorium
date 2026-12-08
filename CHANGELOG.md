# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Before 1.0, a minor version
may contain breaking changes; they are listed under **Changed** or **Removed**.

## [Unreleased]

### Added

- **Finding taxonomy.** A versioned document that defines the findings an inspection can record:
  categories, and finding types with their fields, infraction flag, default severity, conflicts,
  report summary template, search keywords, correction mappings and an optional reference marked as
  verified or not. Every label and template exists in each language the document declares, and the
  document is validated as a whole. See `docs/outcomes.md`.
- **Strict taxonomy rules, since an approved taxonomy can never change:**
  - a type is line-level when it has a `line` field, which must be the one field named `line_no`,
    and only then may its summary use `{line_no}`;
  - a correction on a line must fill `line_no` from `$line_no`, `$line_no` exists only on line
    corrections, an added or removed line gives nothing but its number, numeric values fill only
    `number` or `amount` fields, text values only `string` or `text` fields, and `enum` fields are
    never pre-filled;
  - conflicts are listed on both types and only once, and apply per line between line-level types;
  - type codes take ASCII digits only, language tags may carry a region (`fr-CH`), and texts may
    not contain control or bidirectional characters;
  - at most 20 problems are reported at a time.
- **Taxonomy lifecycle and API.** `POST /v1/taxonomies`, `GET /v1/taxonomies` (summaries with the
  document's hash and counts), `GET /v1/taxonomies/active`, `GET /v1/taxonomies/{version}`,
  `POST .../approve` and `POST .../reject`. A draft is approved by someone other than its author,
  and approval supersedes the active version. Each write is audited with the SHA-256 of the
  document.
- **Database migration 0002.** The `taxonomy_versions` table. On PostgreSQL, triggers refuse to
  delete taxonomy versions, to change a document even in draft, to move a status other than draft
  to active or rejected and active to superseded, and to rewrite a review.
- **Permissions.** `outcomes:read` (reads the taxonomy) for `verifier`, `rule_author`,
  `rule_approver`, `risk_admin` and `auditor`; `taxonomy:write` and `taxonomy:approve` for
  `risk_admin`. The `integrator` role gets neither.
- **Example taxonomy.** `examples/taxonomy/findings-v1.json`: 10 categories and 69 finding types in
  English and French, with correction mappings, valuation estimates based on the methods of the WTO
  Valuation Agreement, and references that are marked to verify.

- **Web console, first slice** (`console/`, ADR 0010). React 19, TypeScript and Vite, with a client
  generated from the API's OpenAPI description, English and French message catalogues, and
  self-hosted IBM Plex fonts. Screens: development sign-in; the findings list in force, by
  category, with an accent-insensitive search and the detail of each finding type; the versions of
  the findings list, the upload of a new version, and the review of a draft with what changed since
  the version in force. Navigation follows the person's roles; the API still checks every request.
- **Development sign-in route.** `POST /v1/dev/sign-in` signs a development token for a subject and
  known roles, without a password. It exists only with an explicit `PORTORIUM_DEV_SIGN_IN=true`
  in development with `PORTORIUM_AUTH_MODE=dev`; the service logs a warning at startup when it is
  on, and production refuses the setting.
- **`GET /v1/console/config`**, public and read-only: whether development sign-in is offered.
- **The API serves the built console** under `/console/` when `PORTORIUM_CONSOLE_DIR` names the
  build, with a strict content security policy, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer` and `Permissions-Policy`. Unknown pages fall back to `index.html`.
  The Docker image builds and serves the console.
- **Each taxonomy version carries its fingerprint.** `GET /v1/taxonomies/{version}`, `/active` and
  the write routes return `document_sha256`.
- **`make dev` and `make dev-reset`.** A local runner without Docker: generated secrets, signing key
  and SQLite database in `.dev/`, migrations, a seeded findings list with a draft to review, the
  API on port 18080 and the console's development server on port 5174.
- **CI** lints, type-checks, tests and builds the console, checks its bundle budget, fails when its
  generated client is stale, and runs the Playwright journeys, axe and the CSP check against the
  build served by the API.

### Changed

- Tokens delegated to an assistant can also read the finding taxonomy (`outcomes:read`), within
  what the user's own roles allow.

## [0.1.0] - Unreleased

The first version: the decision core as an API service. There is no user interface yet.

### Added

- **Canonical declaration model.** One country-neutral shape for a declaration and its lines.
  Amendments are separate versions of the same declaration.
- **Rule expression language.** Rule conditions as JSON trees with five node types (`comparison`,
  `all_of`, `any_of`, `not`, `rule_ref`), ten operators and a catalogue of 29 features computed from
  the declaration. Evaluation fails closed on missing data, unknown features and incompatible
  operators. See `docs/rule-language.md`.
- **Rule lifecycle.** Versioned rules with the statuses draft, in review, rejected, active, paused,
  superseded and retired. A published version never changes. Only its author can edit a draft, and
  the author or submitter of a version cannot approve or resume it.
- **Decision policy as data.** A versioned policy document defines the channels, the control types,
  the signal thresholds and the random control group. The creator of a policy cannot approve it.
  See `docs/decision-policy.md`.
- **Decision engine.** Signals are composed, not averaged: the strictest channel that anything calls
  for wins, rule hits take precedence over signal thresholds within a channel, and a mandatory rule
  sets a floor on the control type.
- **Random control group.** A draw for every declaration from an HMAC of the declaration identifier
  and a secret seed, with per-segment rates. The outcome before selection is kept as the baseline.
- **Stored, replayable decisions.** `POST /v1/decisions` is idempotent per declaration version and
  stores everything needed to reproduce the decision. `POST /v1/decisions/{id}/verify` compares the
  stored decision, its policy and its rule versions with the hashes recorded in the audit log, then
  re-runs the engine on the stored inputs.
- **Two views of a decision.** A caller with `decisions:read` only (the `integrator` role used by
  connectors) receives the outcome. The reasons (snapshot, baseline, rule hits, signals, random
  draw) need `decisions:inspect`.
- **Hash-chained audit log.** Every state change appends an entry in the same transaction, and the
  chain can be verified. On PostgreSQL, triggers refuse changes to the audit log and to decisions,
  the removal of rule and policy versions, and changes to published rule content and to policy
  documents. A role that owns the tables can remove these protections; see `SECURITY.md`.
- **Authentication and authorisation.** OIDC bearer tokens with pinned algorithms, six roles
  (`integrator`, `verifier`, `rule_author`, `rule_approver`, `risk_admin`, `auditor`) mapped to
  permissions, enforced in the API layer. Refused requests are logged. A development sign-in mode
  for evaluation and tests.
- **Plugin registry and contract version 1.** Plugins are separate services registered by manifest.
  Signal providers are called in parallel during a decision, each within its `timeout_ms`; a failing
  or unusable plugin never fails the decision. Platform-signed service tokens, and read-only
  delegated tokens for assistants, with the public key published as a JWKS. See `docs/plugins.md`.
- **Reference plugin.** `examples/plugins/value_outlier`, a minimal signal provider.
- **Command line.** `portorium serve`, `portorium db upgrade` and `portorium dev-token`.
- **Packaging.** A container image (`Dockerfile`), an evaluation stack (`compose.yaml`) and database
  migrations for PostgreSQL.
- **Project files.** Contribution guide, code of conduct, security policy, governance, continuous
  integration on Python 3.12 and 3.13 and against PostgreSQL 17.

[0.1.0]: https://github.com/FrancoisChastel/Portorium/tree/main
