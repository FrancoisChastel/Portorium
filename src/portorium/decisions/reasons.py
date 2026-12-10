"""The reasons an officer is given for a decision (ADR 0013).

Officers' screens do not label random checks. A reason names what called for a control (a rule
that fired, with the values that made it fire, or a signal that met a threshold) and never what it
recommended: a recommendation below the outcome would reveal that the random draw raised it. For
the same reason a signal that met several thresholds is one reason, and the thresholds are not
shown.

A version held at its standing (ADR 0015) is also given a reason of kind ``standing``: the control
stands since a lower version. It is given whenever there is a standing, whether or not the standing
raised the outcome, and without what the standing holds: either would tell an outcome the version's
own content called for from one the draw raised.

This module is pure. It reads the stored rule hits, the stored signals, the stored standing and the
stored policy, and nothing that depends on the random draw.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from portorium.decisions.policy import PolicyDocument
from portorium.decisions.standing import Standing
from portorium.rules.models import RuleHit, Trigger

PLUGIN_SEPARATOR = "."


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RuleReason(_Frozen):
    """A rule that fired, with the conditions that matched."""

    kind: Literal["rule"] = "rule"
    rule_id: str
    version: int
    title: str
    triggers: list[Trigger]


class SignalReason(_Frozen):
    """A service's signal that met at least one of the policy's thresholds."""

    kind: Literal["signal"] = "signal"
    signal: str
    plugin_id: str
    score: float


class StandingReason(_Frozen):
    """A lower version of the declaration was given a control, which this version keeps."""

    kind: Literal["standing"] = "standing"
    since_version: int


Reason = Annotated[RuleReason | SignalReason | StandingReason, Field(discriminator="kind")]


def reasons_for(
    rule_hits: Sequence[RuleHit],
    signals: Mapping[str, float],
    policy: PolicyDocument,
    standing: Standing | None = None,
) -> list[Reason]:
    """Rule hits the policy's vocabulary knows, in their stored order, then met signals by name,
    then the standing when there is one."""
    rules: list[Reason] = [
        RuleReason(rule_id=hit.rule_id, version=hit.version, title=hit.title, triggers=hit.triggers)
        for hit in rule_hits
        if policy.knows(hit.channel, hit.control_type)
    ]
    met = sorted({t.signal for t in policy.signal_thresholds if t.met_by(signals)})
    stands: list[Reason] = (
        [] if standing is None else [StandingReason(since_version=standing.since_version)]
    )
    return [
        *rules,
        *(
            SignalReason(
                signal=name, plugin_id=name.partition(PLUGIN_SEPARATOR)[0], score=signals[name]
            )
            for name in met
        ),
        *stands,
    ]
