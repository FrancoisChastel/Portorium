"""The reasons an officer is given for a decision (ADR 0013).

Officers' screens do not label random checks. A reason names what called for a control (a rule
that fired, with the values that made it fire, or a signal that met a threshold) and never what it
recommended: a recommendation below the outcome would reveal that the random draw raised it. For
the same reason a signal that met several thresholds is one reason, and the thresholds are not
shown.

This module is pure. It reads the stored rule hits, the stored signals and the stored policy, and
nothing that depends on the random draw.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from portorium.decisions.policy import PolicyDocument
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


Reason = Annotated[RuleReason | SignalReason, Field(discriminator="kind")]


def reasons_for(
    rule_hits: Sequence[RuleHit], signals: Mapping[str, float], policy: PolicyDocument
) -> list[Reason]:
    """Rule hits the policy's vocabulary knows, in their stored order, then met signals by name."""
    rules: list[Reason] = [
        RuleReason(rule_id=hit.rule_id, version=hit.version, title=hit.title, triggers=hit.triggers)
        for hit in rule_hits
        if policy.knows(hit.channel, hit.control_type)
    ]
    met = sorted({t.signal for t in policy.signal_thresholds if t.met_by(signals)})
    return rules + [
        SignalReason(
            signal=name, plugin_id=name.partition(PLUGIN_SEPARATOR)[0], score=signals[name]
        )
        for name in met
    ]
