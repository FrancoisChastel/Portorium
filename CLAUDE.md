# CLAUDE.md

Guidance for AI coding agents (and people) working in this repository.

## What this project is

Portorium is an open-source customs risk-management platform. The core is a Python API service that
decides, for each customs declaration, which channel and control type it gets, and stores everything
needed to explain and reproduce that decision. Analytical and AI capabilities (machine-learning
scorers, documentary control, legal and data assistants, declaration-system connectors) are
**plugins**: separate services in their own repositories that talk to the core through a versioned
contract.

Read `docs/architecture.md` before making a structural change, and `docs/plugins.md` before touching
anything under `src/portorium/plugins/`.

## Commands

```bash
uv sync                          # install
uv run ruff check .              # lint
uv run ruff format .             # format
uv run mypy                      # type-check (strict)
uv run pytest                    # tests, fails under 80% coverage
uv run pytest tests/unit -q --no-cov   # fast loop on the kernel
uv run portorium serve           # run the API (needs PORTORIUM_* settings, see .env.example)
uv run portorium db upgrade      # apply migrations
make dev                         # API and console locally, seeded, no Docker (see console/README.md)
```

`make check` runs lint, format check, types and tests together. All four must pass before a change
is done.

## Layout

```text
src/portorium/
├── declarations/   canonical declaration model (the only shape the core reasons about)
├── rules/          expression language, feature catalogue, evaluator, lifecycle, API
├── decisions/      policy document, sampler, pure decision engine, stored decisions, API
├── index/          decision index: rows per decision, control-group unit, amendment flag
├── plugins/        contract (manifest, signal protocol), registry, HTTP client, API
├── audit/          hash-chained append-only log
├── outcomes/       finding taxonomy: document, validation, versions and API
├── inspections/    inspection drafts: hash-chained events, pure fold and checks, lists, API
├── reports/        signed reports: frozen inputs, pure builder and renderer, signature, revisions
├── statistics/     rule and control-group statistics: pure intervals and figures, reads, API
├── configuration/  deployment settings: languages, labels, checklists, versions and API
├── auth/           token verification, roles and permissions, platform signing keys
├── settings.py     every setting, validated at startup
└── main.py         application factory
migrations/         Alembic revisions
console/            the web console (React, TypeScript, Vite), served by the API under /console/
scripts/            development tools: the local runner, its seed, the console's OpenAPI export
examples/plugins/   a reference signal provider
docs/               architecture, plugin contract, rule language, decision policy, ADRs
```

Code is organised by feature, not by layer. A feature folder holds its models, service, API and
persistence together.

## The kernel is pure

`rules/expression.py`, `rules/features.py`, `rules/evaluator.py`, `decisions/policy.py`,
`decisions/sampler.py`, `decisions/engine.py`, `decisions/standing.py` and `decisions/reasons.py`
take values and return values. They do no I/O, read no clock and hold no state. Keep them that way:
it is what makes a past decision reproducible.
Anything that needs the database, the network or the time belongs in a `service.py`.

## Design rules that are not up for negotiation

A change that breaks one of these needs an ADR and a maintainer's agreement first.

1. **Compose, never average.** Independent signals are combined by the decision policy in strictness
   order. Do not introduce a blended or weighted score.
2. **Every decision is reproducible.** A decision stores the declaration snapshot, the rule versions
   evaluated, the signals received, the policy version, the seed identifier and, when a lower version
   of the declaration was given a control, the standing it was held at (ADR 0015). Do not make the
   engine depend on anything that is not stored.
3. **The random control group is independent.** It is drawn for every declaration version, from
   the declaration id and a secret seed only, against the rate of that version's segment. A
   declaration selected at any version stays in the control group, counted once at its first
   selected version. Nothing may filter, skip or bias it.
4. **Fail closed in rules, fail visibly everywhere.** A rule never fires on missing data. A plugin
   that fails never fails a decision, and the failure is recorded on the decision.
5. **Whoever writes it cannot approve it.** Rules and policies need a second person. The check is on
   identity, enforced in the API, never only in a UI.
6. **AI advises.** A plugin can score, explain and draft. It cannot publish a rule, change a policy
   or decide a channel.
7. **Nothing country-specific in the core.** Channels, control types, offices, regimes and sampling
   rates are data. No national terminology, law, currency or language in `src/portorium/`.
8. **The audit log is append-only.** There is no update or delete path and none may be added.

## Conventions

- Python 3.12+, full type hints, `mypy --strict` clean. Pydantic models are frozen and reject unknown
  fields at trust boundaries (API requests); plugin *responses* ignore unknown fields so plugins can
  evolve.
- Do not mutate inputs; return new values.
- Functions under about 50 lines, files under about 400. Split by responsibility.
- Validate at boundaries and handle errors explicitly. API errors use the response envelope with a
  stable `code`; never return exception text, tokens or secrets.
- No `print`. Use `logging`; never log tokens, secrets or full declarations.
- Tests first. Name tests after the behaviour (`test_author_cannot_approve_their_own_rule`), use
  Arrange-Act-Assert, and build data with `tests/factories.py`.
- Database changes go through a new Alembic revision; never edit a released revision.
- Conventional commits: `<type>: <description>` with feat, fix, refactor, docs, test, chore, perf, ci.

## How to work here

- State assumptions and ask when a requirement is ambiguous. Do not pick an interpretation silently.
- Write the minimum that solves the problem. No speculative options, abstractions or configuration.
- Touch only what the task needs. Mention unrelated problems; do not fix them in the same change.
- Turn the task into something verifiable (a failing test, a command that must succeed) and loop
  until it passes.
- A change to the plugin contract, the rule language or the decision policy format is a change to a
  public interface: update the matching file in `docs/` and `CHANGELOG.md` in the same change.

## What not to do

- Do not copy code from a plugin repository into the core. Plugins are separate works and several
  are under different terms; integrate through the contract.
- Do not add a dependency for something the standard library or an existing dependency already does.
- Do not weaken a check to make a test pass (coverage gate, lint rule, type strictness, a design
  rule above). Fix the code, or raise the question.
