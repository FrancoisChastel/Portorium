## Summary

<!-- What this pull request changes, in a few sentences. -->

## Why

<!-- The problem it solves. Link the issue or the decision record: "Closes #123". -->

## How it was tested

<!-- The tests you added or changed, and anything you checked by hand. -->

## Checklist

- [ ] `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` and `uv run pytest` pass
      (`make check`).
- [ ] Tests were written first and cover the behaviour that changed.
- [ ] Documentation is updated where a public interface changed (`docs/rule-language.md`,
      `docs/decision-policy.md`, `docs/plugins.md`, the README).
- [ ] `CHANGELOG.md` has an entry if a user or an operator would notice the change.
- [ ] A database change comes with a new migration.
- [ ] Commits follow `<type>: <description>` and are signed off (`git commit -s`).
- [ ] No secret, token or real declaration data is included.

### Design principles

This change keeps all of the following true, or it comes with an accepted decision record:

- [ ] Signals are composed, never averaged.
- [ ] Every decision is reproducible from stored data.
- [ ] The random control group is drawn for every declaration and is never pre-filtered.
- [ ] AI and plugins advise; they do not publish a rule or decide alone.
- [ ] Whoever writes a rule or a policy cannot approve it.
- [ ] Nothing country-specific is added to the core.
