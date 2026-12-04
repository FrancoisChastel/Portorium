# Contributing to Portorium

Thank you for considering a contribution. This document explains how to set up the project, what a
change must satisfy before it is merged, and the design principles reviewers will hold it to.

By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you start

- **A bug or a small improvement:** open an issue, or go straight to a pull request if the fix is
  obvious.
- **A larger change** (a new feature, a change to a public interface, a new dependency): open an
  issue first so the direction can be agreed before you write code. See
  [Proposing a larger change](#proposing-a-larger-change).
- **A security problem:** do not open an issue. Follow [SECURITY.md](SECURITY.md).

## Set up

You need Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/FrancoisChastel/Portorium.git
cd Portorium
uv sync
```

`uv sync` creates `.venv` and installs the project with its development tools from `uv.lock`.

To run the service locally, copy `.env.example` to `.env`, set the secrets as the comments in that
file explain, then:

```bash
uv run --env-file .env portorium db upgrade
uv run --env-file .env portorium serve
```

`docker compose up` starts an evaluation stack with PostgreSQL instead; see `compose.yaml`.

## Checks that must pass

Run these before you push. Continuous integration runs the same four on Python 3.12 and 3.13, and
runs the migrations and the tests again against PostgreSQL 17.

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

`make check` runs all four. `uv run ruff format .` (or `make format`) rewrites files to the expected
format.

| Check | What it enforces |
|---|---|
| `ruff check` | Lint rules selected in `pyproject.toml`, including security checks and a ban on `print` |
| `ruff format --check` | Formatting, line length 100 |
| `mypy` | Strict typing of `src`, `tests` and `examples` |
| `pytest` | All tests pass and branch coverage of `portorium` is at least 80% |

Do not weaken a check to make a change pass. If a rule is wrong for the project, say so in the pull
request and change the rule in its own commit.

## Tests come first

Write the test before the implementation.

1. Write a test that describes the behaviour and watch it fail.
2. Write the smallest change that makes it pass.
3. Refactor with the tests green.

The coverage gate is part of `uv run pytest`: the run fails below 80%. Coverage is a floor, not the
goal. Every invariant the documentation states (who may approve, what a rule matches, how a decision
is composed) needs a test that would fail if the invariant were broken.

Conventions:

- `tests/unit/` holds tests of pure logic. `tests/api/` holds tests of HTTP behaviour.
- Name a test after the behaviour it checks, for example
  `test_comparison_on_missing_value_never_matches`.
- Structure each test as arrange, act, assert.
- Build test data with the helpers in `tests/factories.py`.
- For a quick loop on the decision kernel: `uv run pytest tests/unit -q --no-cov`.

### Tests that need PostgreSQL

By default every test that touches a database uses SQLite in memory. Three groups only make sense
on PostgreSQL and are skipped otherwise (the summary line shows them as skipped):

| File | What it checks |
|---|---|
| `tests/unit/test_database_guards.py` | The triggers that refuse changes to the audit log, decisions, published rule content and policy documents |
| `tests/unit/test_migrations.py` (two tests) | The migration gives exactly the mapped schema on PostgreSQL, and the audit trigger works |
| `tests/api/test_concurrency.py` | Concurrent writers keep one audit chain; concurrent requests give one decision and one active policy |

Set `PORTORIUM_TEST_DATABASE_URL` to run the **whole** suite against PostgreSQL, these included.
The suite migrates that database once and empties its tables before each test, so point it at a
database you can throw away:

```bash
docker run --rm -d --name portorium-test-db -p 127.0.0.1:5433:5432 \
    -e POSTGRES_USER=portorium -e POSTGRES_PASSWORD=test -e POSTGRES_DB=portorium postgres:17
PORTORIUM_TEST_DATABASE_URL=postgresql+psycopg://portorium:test@127.0.0.1:5433/portorium \
    uv run pytest
docker rm -f portorium-test-db
```

Continuous integration does the same. Run it locally whenever you touch a migration, a model, the
audit log or anything that locks rows. If you change migration `0001` in place before the first
release, start from an empty database: the suite only applies migrations that have not run yet.

Tests that tamper with protected rows must do it inside `tests.support.tampering(session)`, which
switches the triggers off for the duration on PostgreSQL.

## Code conventions

- Full type hints. `mypy` runs in strict mode.
- Small functions (under 50 lines) and small files (under 400 lines), organised by feature.
- Do not mutate arguments. Return new values.
- Handle errors explicitly. API errors use the response envelope with a stable code and never
  expose exception text.
- No `print`; use `logging`. Never log tokens, secrets or full declarations.
- No secrets in the repository, including in tests and examples.
- A database change is a new Alembic revision under `migrations/`.
- The decision kernel (`rules/expression.py`, `rules/features.py`, `rules/evaluator.py`,
  `decisions/policy.py`, `decisions/sampler.py`, `decisions/engine.py`) stays pure: no database, no
  network, no clock.

## Commits

Use conventional commits:

```text
<type>: <description>

<optional body>
```

Types: `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `perf`, `ci`.

Write the description in the imperative ("add", not "added"). Use the body to explain why the change
is needed when the description is not enough.

### Developer Certificate of Origin

Every commit must be signed off:

```bash
git commit -s -m "fix: reject a policy whose random channel is the default channel"
```

The `-s` flag adds a `Signed-off-by:` line with your name and email. By adding it you certify the
[Developer Certificate of Origin 1.1](https://developercertificate.org/): that you wrote the change
or otherwise have the right to submit it under the project's licence. Pull requests with unsigned
commits are not merged.

## Pull requests

- Keep a pull request to one concern. A refactor and a feature are two pull requests.
- Fill in the template: what changed, why, and how you tested it.
- Add or update tests for every behaviour you change.
- Update the documentation in the same pull request when you change a public interface. The rule
  language, the decision policy format, the plugin contract and the HTTP API are public interfaces;
  their references are in `docs/`.
- Add an entry to `CHANGELOG.md` for any change a user or an operator would notice.
- Make sure the four checks pass. A maintainer reviews once CI is green.
- Expect review comments that cite the design principles below. They are not negotiable in a pull
  request; changing one needs an architecture decision record first.

A maintainer merges a pull request when it has been reviewed and no objection is outstanding. See
[GOVERNANCE.md](GOVERNANCE.md).

## Proposing a larger change

A decision with lasting consequences is recorded as an architecture decision record (ADR) under
[`docs/adr/`](docs/adr/). This applies to a change that:

- alters a public interface in a way existing users would notice;
- adds a runtime dependency or a new component;
- touches one of the design principles below;
- changes the security model.

To propose one, copy `docs/adr/0000-template.md`, give it the next number, describe the context, the
decision, its consequences and the alternatives you considered, and open a pull request containing
only the record. Implementation follows once the record is accepted.

## Design principles

These are the properties that make Portorium worth using. Reviewers cite them by name.

- **Compose, never average.** Each layer (rules, plugin signals, the random control group) gives its
  own answer. The decision policy combines them in order of strictness. No change may introduce a
  blended or weighted score across layers.
- **Reproducible decisions.** Every decision can be recomputed from stored data: the declaration
  snapshot, the rule versions evaluated, the signals received, the policy version and the seed
  identifier. The engine must not depend on anything that is not stored with the decision.
- **An unfiltered random control group.** The draw is made for every declaration, from the
  declaration identifier and a secret seed only. Nothing may pre-filter, skip, exempt or bias it.
- **AI and plugins advise.** A plugin can score, explain and draft. It cannot publish a rule, change
  a policy or decide a channel on its own, and its failure never fails a decision.
- **The author cannot approve.** Whoever writes or submits a rule or a policy cannot approve it. The
  check is on identity, in the API, not on role and not in a user interface.
- **Nothing country-specific in the core.** Channels, control types, offices, regimes and sampling
  rates are data defined by the policy and the declarations. No national terminology, law, currency
  or language belongs in `src/portorium/`. Jurisdiction-specific knowledge belongs in a plugin or in
  a deployment's own policy and rules.

[`CLAUDE.md`](CLAUDE.md) lists the engineering rules that follow from these principles, for people
and for AI coding agents.

## Licence of contributions

Portorium is licensed under the GNU Affero General Public License, version 3 or (at your option)
any later version (`AGPL-3.0-or-later`). By submitting a contribution you agree that it is licensed
under the same terms. Do not submit code you cannot license this way, and do not copy code from a
plugin repository into the core: plugins are separate works and may carry other licences.

Plugins themselves are not contributions to this repository. They are separate services that talk to
the core over HTTP and choose their own licence; see [`docs/plugins.md`](docs/plugins.md).
