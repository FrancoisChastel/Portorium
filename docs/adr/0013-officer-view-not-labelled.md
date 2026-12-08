# 0013. Officers' screens do not label random checks; they are not blind

- Status: accepted
- Date: 2026-12-08

## Context

Every statistic in Portorium is measured against the random control group (ADR 0005, ADR 0007).
If officers treat random checks more lightly than other inspections, fewer problems are found in
them, and every rule looks better than it is.

The maintainer decided that officers must not be told which declarations were random checks. But
officers also need guidance: the reasons a declaration was selected tell them what to check.

These two goals cannot both be met fully. Under the composition algorithm (ADR 0003), a
declaration reaches a stricter channel only through a rule hit or a met signal threshold, unless
the random draw raised it. So a controlled declaration shown with no reason **is** a random check,
and an attentive officer can tell.

## Decision

Officers' screens **do not label** random checks, and every other leak is closed. 0.2 does not
claim the checks are blind.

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
  - The audit log and verification are not decision views. An officer who is also given the
    `auditor` or `risk_admin` role can read a decision's baseline there, so operators should not
    combine those roles with `verifier`.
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

## Alternatives considered

- **Blind inspections:** no reasons for any officer. This closes the inference, but takes away the
  guidance that is a core idea of the console, and lowers detection on targeted inspections.
- **Decoy reasons on random checks.** That would mislead officers and corrupt the reason checks
  that measure rules.
- **Showing everything,** as the prototype did. That makes the bias certain.
