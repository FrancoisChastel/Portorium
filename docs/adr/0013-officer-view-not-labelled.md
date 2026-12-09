# 0013. Officers' screens do not label random checks; they are not blind

- Status: accepted, amended 2026-12-09: accounts that combine the officer role with one that
  reveals the draw are refused
- Date: 2026-12-08

## Context

Every statistic in Portorium is measured against the random control group (ADR 0005, ADR 0007).
If officers treat random checks more lightly than other inspections, fewer problems are found in
them, and every rule looks better than it is.

The maintainer decided that officers must not be told which declarations were random checks. But
officers also need guidance: the reasons a declaration was selected tell them what to check.

These two goals cannot both be met fully. Under the composition algorithm (ADR 0003), a
declaration reaches a stricter outcome only through a rule hit or a met signal threshold, unless
the random draw raised it. So an outcome stricter than its reasons would usually give hints at a
random check, a controlled declaration shown with no reason **is** one, and an attentive officer
can tell. This cannot be closed without hiding the outcome, which the officer needs.

## Decision

Officers' screens **do not label** random checks: the officer view hides the draw. 0.2 does not
claim the checks are blind, and it accepts one exposure: the inference above. Officers who would
also hold a role that reveals the draw are refused (below).

- **An officer view of decisions, `decisions:instruct`.**
  - It shows the outcome as an instruction, the reasons and the services that failed.
  - It never shows the baseline, the basis, the random draw, or a reason's recommended outcome (a
    recommendation below the outcome would reveal that it was raised).
- **The officer view takes precedence.** Any principal holding `decisions:instruct` gets the
  officer view on every route that returns a decision, whatever other roles they hold. Tokens
  delegated by an officer get it too. Assistants read decisions only through the core.
  - This was first written as `outcomes:record`. That permission arrives with inspections in P2,
    so P1b carries precedence on `decisions:instruct`, which only the `verifier` role has. The
    officers who will record outcomes are the same people.
  - Precedence covers decision routes only. Elsewhere, a reason's rule version gives its
    recommendation, the policy the random outcome, and the audit log and decision verification
    the baseline itself. Those reads are what rule authors, approvers, administrators and
    auditors are for, so they cannot be hidden from them.
- **No account is both.** A token whose roles grant `decisions:instruct` together with
  `rules:read`, `policies:read`, `audit:read` or `decisions:verify` is refused on every route
  (`403 role_conflict`), whether a development token, the identity provider's or one delegated
  to an assistant. Today that is `verifier` with `rule_author`, `rule_approver`, `risk_admin` or
  `auditor`.
  - The rule is on permissions, in `src/portorium/auth/permissions.py`, so a role added later is
    judged by what it grants.
  - The token is refused rather than a role dropped: an operator has to split the account, and
    would not notice a role quietly ignored. The refusal names the permissions in conflict and
    is logged with the subject and the roles.
  - Precedence stays, as defence in depth.
  - This was first only advised (account separation in the operators' checklist), on the
    grounds that code cannot close it. Code cannot hide these reads from the roles that need
    them, but it can refuse to let one account hold both.
- **Nothing to choose from.** These arrive with inspections in P2:
  - Lists of waiting inspections show no reason counts.
  - "Start next" serves the oldest inspection first, so declarations with no reason cannot be left
    for last.
- **Substance for every inspection.** Each control type has a standard checklist, so an inspection
  with no reason is still guided.
- **Measured, not assumed.** Analysts compare random and targeted inspections on waiting time,
  active time, completeness, checklist coverage and outcome capture, as office or network
  aggregates only. A gap means the leak matters, and the administration can act.

## Consequences

- Officers keep the guidance that makes inspections effective.
- An officer who infers a random check gains nothing from it in the worklist, and lighter
  inspections show in the monitor.
- The statistics carry a documented, measured risk rather than an unstated one.
- An account that combines the `verifier` role with `rule_author`, `rule_approver`, `risk_admin`
  or `auditor` is refused. Deployments that gave officers such roles must split them between
  accounts before upgrading. A person who holds two accounts can still put what they read
  together; that is for the administration's staffing, not for code.

## Alternatives considered

- **Blind inspections:** no reasons for any officer. This closes the inference, but takes away the
  guidance that is a core idea of the console, and lowers detection on targeted inspections.
- **Decoy reasons on random checks.** That would mislead officers and corrupt the reason checks
  that measure rules.
- **Showing everything,** as the prototype did. That makes the bias certain.
- **Account separation as advice only,** as first written. One misconfigured account undoes the
  officer view, and nothing tells the operator.
- **Dropping one of the roles** from a token that holds both. The account would keep working while
  being wrong, the operator would not learn it, and which role to drop is a guess.
