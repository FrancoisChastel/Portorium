# Governance

Portorium is a young project. This document describes how it is run today, not how a larger project
would be run. It will change as the community grows, through the same process as any other change.

## Maintainers

There is one maintainer today: the owner of the repository. The maintainer reviews and merges pull
requests, cuts releases, handles security reports and enforces the Code of Conduct.

A single maintainer is a risk for anyone who depends on the project. Adding maintainers from more
than one organisation is a goal.

## How decisions are made

**Pull requests: lazy consensus.** A change is proposed as a pull request. If it passes the checks,
has been reviewed, and nobody has raised an objection that is still open, a maintainer merges it.
Silence is agreement. An objection must come with a reason, and is resolved in the pull request by
discussion or by changing the proposal. If discussion does not settle it, the maintainer decides and
writes down why.

**Architectural choices: decision records.** A decision with lasting consequences is written as an
architecture decision record under [`docs/adr/`](docs/adr/) and accepted through a pull request
before it is implemented. Records are numbered and never rewritten; a later record supersedes an
earlier one. [CONTRIBUTING.md](CONTRIBUTING.md) lists what needs a record.

**Design principles.** The principles listed in [CONTRIBUTING.md](CONTRIBUTING.md) are not changed
by an ordinary pull request. Changing one needs an accepted decision record that names the principle
and explains what replaces it.

**The maintainer's own changes** go through pull requests and the same checks. While there is one
maintainer they cannot always be reviewed by a second person; that limit is the main reason to add
maintainers.

## Becoming a maintainer

A contributor becomes a maintainer by doing the work over time:

- several merged contributions that show an understanding of the code and of the design principles;
- reviews of other people's pull requests that are careful and constructive;
- reliable behaviour in line with the Code of Conduct.

An existing maintainer nominates the contributor in a public issue. With one maintainer, the
nomination stands if no substantiated objection is raised. Once there are several maintainers, a
nomination needs the agreement of a majority of them.

A maintainer who is no longer active may step down, or is moved to emeritus status after a long
absence, by the same process.

## Compatibility commitments

**The plugin contract is versioned.** Plugins live in other repositories and are maintained by
other people, so the contract in [`docs/plugins.md`](docs/plugins.md) is treated as a public
interface:

- an additive change (a new optional field) does not change the contract version;
- a breaking change creates a new contract version and needs a decision record;
- the previous version stays supported for a deprecation period of at least six months after the
  new one is released, and the changelog announces the removal date.

**The rule language and the decision policy format** are stored as data by every deployment. A
change that would alter the meaning of an existing rule or policy needs a decision record and a
migration path.

**Before 1.0** the HTTP API may still change between minor versions. Every such change is listed in
[CHANGELOG.md](CHANGELOG.md).

## Security and conduct

Security reports are handled privately as described in [SECURITY.md](SECURITY.md). Conduct reports
are handled as described in the [Code of Conduct](CODE_OF_CONDUCT.md).

## Changing this document

Open a pull request. A change to governance stays open for comment longer than a code change, so
that people affected by it have time to respond.
