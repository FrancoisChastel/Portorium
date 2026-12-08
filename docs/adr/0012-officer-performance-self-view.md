# 0012. An officer's own performance view, in balanced pairs, without ranking

- Status: accepted, deferred to 0.3 (plan revision 6)
- Date: 2026-12-08

## Context

Administrations sign performance contracts with officers or units. Each officer should be able to
see, live, how their own work is going, even if they have never read their contract.

Measuring people is where systems like this do the most damage:
- a hit-rate target rewards weak findings;
- a revenue target rewards over-valuation and many small disputes;
- a speed target rewards shallow checks;
- rankings breed cherry-picking.

Two further constraints: figures must never reveal which declarations were random checks
(ADR 0013), and figures about employees are personal data, often covered by labour
law (gap G15).

The best-documented customs experience is the Cameroon performance contracts. Their eight
objectives came in opposing pairs, speed against enforcement, so that each limited the other's
harm. Most of them targeted bad practices rather than output, and their thresholds were the
offices' own medians over previous years.

## Decision

- **Self-view only.** An officer sees their own figures and nobody else's. No ranking, no
  colleague's name, no streaks or quotas. In 0.2, supervisors get no individual figures.
- **Balanced pairs, no overall score.** The indicators are grouped so that every figure that could
  be pushed sits next to the one that would suffer:
  - speed with care;
  - findings with their substance;
  - contribution with independence.
- **Behaviour, not luck.** The figures that come first are the ones the officer controls:
  timeliness, completeness, recorded evidence, answering the reasons for an inspection. Outcomes
  (problems found, value found, suggestions accepted) are shown for context only and never
  coloured good or bad.
- **References, not targets.**
  - Each figure is shown with the office's median over the previous 12 months (only when the office
    has at least 5 officers) and with the officer's own previous months.
  - 0.2 sets no targets and makes no "on track" judgement. Only actionable items are flagged, with a
    link to what to do.
  - Targets, if an administration wants them, can be added later as approved, versioned data. That
    is an additive change.
- **Integrity.**
  - Every figure pools all of the officer's inspections. Nothing is split by why a declaration was
    selected.
  - Time comes from the server's inspection sessions.
  - A figure needs at least 15 inspections.
- **Transparency.** Each figure carries its definition and opens the inspections behind it. Every
  read is audited.
- **Off by default.** An administrator turns the view on once the administration has settled its
  legal basis, staff consultation, retention and a rule against disciplinary use without a separate
  process.

## Deferred to 0.3, and why

An independent review before release showed that, in 0.2, this view would distort what it
measures:
- **A de facto target.** "Problems found" next to the office's usual level would act as a target,
  and push findings on random checks.
- **Unfair figures.** Without allocation, they depend on which files an officer picked.
- **Noise.** Figures on a few dozen inspections are noise without intervals.
- **Legal question.** Collecting the data already raises the legal question.

The view comes in 0.3, together with:
- allocation;
- a "goods presented" time;
- intervals and minimum samples on each figure's own denominator;
- a data-protection impact assessment template for administrations.

In 0.2, an officer sees their own open inspections and what is waiting.

## Consequences

- Officers get feedback they can act on ("this declaration has waited five days") instead of a
  league table.
- An administration that wants targets will need a later, additive change. The indicators and
  their references already exist for it to build on.
- Some figures an administration may want, such as findings upheld after appeal, are shown as "not
  yet available" until that data reaches Portorium.
- A supervisor view needs its own decision record, after a legal review, if it ever comes.

## Alternatives considered

- **A leaderboard or a ranking against colleagues,** as in the prototype. Rejected for the
  incentives above, and because it is a profiling and labour-law risk.
- **One composite score.** Easy to read, but it hides trade-offs and invites gaming of the
  heaviest-weighted part. It would also be the only blended score in a system whose first rule is
  "compose, never average".
- **Hit rate and revenue as targets.** Common in practice, but the Cameroon experience had to add
  counter-objectives precisely because of what they cause.
- **Targets in 0.2.** Deferred by the maintainer: they are optional, and a view without them
  already gives officers feedback.
- **No performance view.** Safest, but it leaves officers without feedback, which the maintainer
  rejected.
