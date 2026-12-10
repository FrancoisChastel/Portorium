# 0015. A control, once ordered, stands

- Status: accepted
- Date: 2026-12-09

## Context

A declaration is decided once per version. The draw is the same for every version (ADR 0005),
but each version is compared with the rate of its own segment, and rules read each version's own
content. Since 0.1, a declarant who sees a control could therefore amend into a segment with a
lower rate, or out of what a rule tests, and the decision for the new version was the default
outcome. Statistics already resisted this (a declaration selected at any version stays in the
control group) and inspections followed the strictest version, but a declaration system acting on
the latest decision would release the goods. Each amendment also told the declarant what a rule
tests.

In customs practice a control, once notified, is not undone by the declarant. The Revised Kyoto
Convention lets the declarant amend a goods declaration only if Customs have not begun to check it
or to examine the goods (General Annex, Standard 3.27); later amendment or withdrawal is at
Customs' discretion (Transitional Standards 3.28 and 3.29). The Union Customs Code refuses an
amendment requested after the declarant was told the goods will be examined (Regulation (EU)
No 952/2013, Article 173(2)(a)), and accepts an application to invalidate the declaration only
once that examination has taken place (Article 174(1)). Only an officer lifts a control.

The core cannot refuse an amendment: declarations arrive from the declaration system. It can
refuse to lower the outcome.

## Decision

An amendment never lowers an outcome. A decision takes a new stored input, the **standing**: the
strictest channel and the strictest control type given to any lower version of the declaration,
each in the order of the policy the new version is decided under. The new version's channel and
control type are each raised, separately, to at least the standing's.

- **Applied after the engine.** `decide()` is unchanged; a pure `hold(result, standing, policy)`
  is applied to its result, and `hold(x, None)` is `x`. `baseline`, `basis` and `random` are
  unchanged: the draw is made for every version, and `selected` still means the draw is below the
  version's own rate. The outcome before the hold is kept as `unheld`, as the baseline is kept.
- **Computed by a pure function** (`decisions.standing.standing_of`) from the lower versions'
  stored outcomes and policies, every lower version counting (0.1 did not hold, so a later version
  may have been given less than an earlier one):
  - a channel or control type at its own policy's default gives nothing, and so does one that is
    the current policy's default;
  - a code the current policy defines takes its rank there;
  - a code it does not define gives the current policy's strictest, with a warning;
  - the standing exists when one part is above the current default, and it stands since the
    lowest version that gave such a part.
- **Versions are decided in order.** A version lower than the highest one already decided is
  refused with `409 version_out_of_order`, before any plugin is called and again under the lock.
  Sending a version already decided returns it, as before. Decisions are serialised by the audit
  chain's lock, taken before the lower versions are read and kept until the commit (on SQLite, by
  writing the head, which takes its single write lock). No advisory lock is used. So a standing
  never changes once stored.
- **Stored and verified.** The standing lives in the stored result, under `standing`
  (`since_version`, `channel`, `control_type`, `warnings`), next to `unheld`; the result's hash in
  the decision's audit entry binds both. The audit entry's other facts are unchanged. A result
  without a standing has neither key, so a decision stored before this record reads and replays
  exactly as before. Replay is `hold(decide(...), stored standing, policy)`. The package
  version, which every decision records as its engine version, moves to `0.2.0.dev0` with this
  change. For every decision an engine of that version or later stored (by PEP 440), and for any
  result that has a standing, verification also derives the standing again from the lower
  versions, a missing standing counting as none, and reports differences named
  `standing.since_version`, `standing.channel`, `standing.control_type`, `standing.warnings`, or
  `standing.inputs` when the lower versions cannot be read. So a decision stored without its
  standing by any engine that holds is a mismatch; one recorded by 0.1 is not checked, and its
  engine version is bound by its audit entry.
- **Officers** see a reason of kind `standing`, with the version the control stands since,
  whenever a standing exists, whether or not it raised the outcome, and never its channel or
  control type (ADR 0013). Shown only when it decided, or with what it holds, it would tell an
  outcome the version called for from one the draw raised.
- **Inspections.** The signed report discharges the control; the decision never depends on it.
  - "A newer version is controlled", which brings a reported declaration back to the waiting list
    and allows a new inspection instead of `409 report_exists`, tests the version's outcome
    **before** the standing: otherwise every amendment after a report would be a new control.
  - An inspection follows the latest version when a standing holds it, since that version carries
    every lower version's control in its own policy's order; otherwise (versions decided before
    this record) the strictest, as before. Its reasons are those of every version up to the one
    it is opened on, each once, so the officer keeps the rules that fired on version 1. The
    standing is shown, not checked.
- **Lifting a control is an officer's act.** If version 1 was a mistake corrected in version 2,
  the control order stays; the officer signs the inspection `not_performed`, with its reason,
  which is audited and counted as non-response. The engine has no override.
- **For queries,** the decision also keeps the control type before the standing as a column,
  `unheld_control_type`, which the waiting list reads, and verification checks against the result
  (migration 0008). The decision index records, under `index_version` 2, the version a fact's
  control stands since (`standing_since_version`). A version held only by its standing is no rule
  or threshold flag: flags are a version's own hits and scores.
- **The random-check monitor** tells a random check from a targeted inspection by every version up
  to the one inspected, whose reasons the officer saw, not by the decision the inspection follows.

## Consequences

- Amending neither lowers a control nor probes a rule: a rule that stopped firing changes
  nothing the declarant sees.
- A mistake in an earlier version is corrected in the declaration, and still controlled.
- A later version's decision states the control order on the declaration, not that a control
  remains to be done: a declaration system reads it with the signed report.
- Connectors must send versions in order. A connector that replayed an older version after a newer
  one now gets `409 version_out_of_order`; a version already decided is still answered from what
  was stored.
- A declaration lodged again under a new identifier has no standing and a fresh draw. The core
  cannot link the two. Deployments should not invalidate a declaration once a control has been
  notified until the control has been performed, as the Union Customs Code defers invalidation
  until the examination has taken place; a later connector-supplied "replaces" link could carry
  the standing across.
- A policy that drops a code holds amended declarations at its strictest outcome, with a warning.
- **An amendment after a report can show the draw to an attentive officer.** A version held only
  at the control already reported does not bring the declaration back to the waiting list; one
  whose own outcome is a control does. The draw is the same for every version, so an amendment
  with no reason of its own (only the standing) that comes back to wait was selected by the draw,
  and its inspection status (`waiting` rather than `signed`) shows it. This is accepted as the
  inference of ADR 0013 is, and limited and measured the same way: nothing to choose from,
  "start next" oldest first, and the random-check monitor. Counting such a version as a new
  control is what keeps random checks complete after an amendment; hiding it would hide that the
  goods are to be inspected again.
- The decision has seven stored inputs. Design rule 3 and ADR 0005 are unchanged.

## Alternatives considered

- **Sticky selection in the sampler.** Redundant, since a selection always raises the channel,
  and `selected` would stop meaning what the control group's weights rely on.
- **A floor on the channel only.** An amendment could still swap a physical control for a
  documentary one.
- **Discharging the standing when a report is signed.** Decisions would depend on inspections, and
  verification on their timing.
- **A fresh draw per version.** A second draw is what ADR 0005 rules out.
- **Leaving it to inspections and statistics.** The decision returned would still say release.
- **Binding the standing in the audit entry's facts.** Adding a key there would turn every decision
  stored before this record into a mismatch; the result's hash already binds it.
- **Advisory locks to serialise a declaration's decisions.** SQLite has none; the audit chain's
  lock already serialises every audited write.
