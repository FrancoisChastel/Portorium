"""Compose independent risk signals into one channel decision.

Signals are composed, never averaged. Working from the strictest channel down,
the first channel that anything calls for wins; within a channel, rule hits
take precedence over plugin signal thresholds. The random control group is
drawn independently of every other layer and applied last, with the outcome
that would otherwise have been reached kept as the ``baseline``.

A version of a declaration is then held at its standing (``hold``, ADR 0015):
an amendment never lowers what a lower version was given. ``decide`` does not
know about it; the standing is a stored input, applied after.

This module is pure: the same inputs always produce the same result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from portorium.decisions.policy import Outcome, PolicyDocument
from portorium.decisions.sampler import RandomDraw, sample
from portorium.decisions.standing import Standing
from portorium.declarations.models import Declaration
from portorium.rules.evaluator import evaluate_rules
from portorium.rules.models import EffectiveRule, RuleHit

Layer = Literal["rules", "signals", "default"]
_HELD_ONLY = frozenset({"unheld", "standing"})
"""The result's fields that exist only when a standing held the outcome."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Basis(_Frozen):
    """What determined the baseline outcome."""

    layer: Layer
    rule_ids: list[str] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)


class DecisionResult(_Frozen):
    outcome: Outcome
    baseline: Outcome
    """The outcome before the random control group was applied."""
    basis: Basis
    random: RandomDraw
    rule_hits: list[RuleHit]
    signals: dict[str, float]
    unavailable_signals: list[str]
    """Signals the policy relies on that no plugin supplied for this decision."""
    warnings: list[str]
    unheld: Outcome | None = None
    """The outcome before the standing held it; ``None`` when there is no standing."""
    standing: Standing | None = None
    """What the lower versions gave, which the outcome may not go below (ADR 0015)."""

    @model_serializer(mode="wrap")
    def _without_absent_standing(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A result no standing held is stored without ``unheld`` and ``standing``, exactly as
        before ADR 0015, so that decisions stored by 0.1 replay byte for byte."""
        stored: dict[str, Any] = handler(self)
        return {
            key: value
            for key, value in stored.items()
            if key not in _HELD_ONLY or value is not None
        }


def _strictest_control(policy: PolicyDocument, control_types: Sequence[str]) -> str:
    return max(control_types, key=policy.control_rank)


def _baseline(
    policy: PolicyDocument, hits: Sequence[RuleHit], signals: Mapping[str, float]
) -> tuple[Outcome, Basis]:
    for channel in reversed(policy.channels):
        channel_hits = [hit for hit in hits if hit.channel == channel]
        if channel_hits:
            control = _strictest_control(policy, [hit.control_type for hit in channel_hits])
            basis = Basis(layer="rules", rule_ids=[hit.rule_id for hit in channel_hits])
            return Outcome(channel=channel, control_type=control), basis
        met = [
            threshold
            for threshold in policy.signal_thresholds
            if threshold.channel == channel and threshold.met_by(signals)
        ]
        if met:
            control = _strictest_control(policy, [threshold.control_type for threshold in met])
            basis = Basis(layer="signals", signals=sorted({t.signal for t in met}))
            return Outcome(channel=channel, control_type=control), basis
    return policy.default_outcome, Basis(layer="default")


def _apply_mandatory_floor(
    policy: PolicyDocument, outcome: Outcome, hits: Sequence[RuleHit]
) -> Outcome:
    """A mandatory rule's control type is a floor, whichever channel won."""
    mandatory = [hit.control_type for hit in hits if hit.mandatory]
    if not mandatory:
        return outcome
    control = _strictest_control(policy, [outcome.control_type, *mandatory])
    return Outcome(channel=outcome.channel, control_type=control)


def _apply_random(policy: PolicyDocument, baseline: Outcome, draw: RandomDraw) -> Outcome:
    """Selection only ever raises an outcome: neither channel nor control type goes down."""
    if not draw.selected:
        return baseline
    random = policy.random
    channel = max(baseline.channel, random.channel, key=policy.channel_rank)
    control = _strictest_control(policy, [baseline.control_type, random.control_type])
    return Outcome(channel=channel, control_type=control)


def decide(
    declaration: Declaration,
    rules: Sequence[EffectiveRule],
    signals: Mapping[str, float],
    policy: PolicyDocument,
    seed: bytes,
    seed_id: str,
) -> DecisionResult:
    all_hits = evaluate_rules(rules, declaration)
    hits = [hit for hit in all_hits if policy.knows(hit.channel, hit.control_type)]
    warnings = [
        f"Rule {hit.rule_id} v{hit.version} fired but recommends "
        f"'{hit.channel}/{hit.control_type}', which the active policy does not define."
        for hit in all_hits
        if not policy.knows(hit.channel, hit.control_type)
    ]
    expected = {threshold.signal for threshold in policy.signal_thresholds}
    baseline, basis = _baseline(policy, hits, signals)
    baseline = _apply_mandatory_floor(policy, baseline, hits)
    draw = sample(policy.random, declaration, seed, seed_id)
    return DecisionResult(
        outcome=_apply_random(policy, baseline, draw),
        baseline=baseline,
        basis=basis,
        random=draw,
        rule_hits=all_hits,
        signals=dict(signals),
        unavailable_signals=sorted(expected - signals.keys()),
        warnings=warnings,
    )


def hold(
    result: DecisionResult, standing: Standing | None, policy: PolicyDocument
) -> DecisionResult:
    """``result`` with its channel and its control type each raised to at least ``standing``'s,
    in ``policy``'s order (ADR 0015).

    The outcome it raised is kept as ``unheld`` and the standing with it, whether or not it raised
    anything. The baseline, the basis and the draw are not changed. Without a standing, ``result``
    is returned as it is.
    """
    if standing is None:
        return result
    unheld = result.outcome
    channel = max(unheld.channel, standing.channel, key=policy.channel_rank)
    control_type = _strictest_control(policy, [unheld.control_type, standing.control_type])
    return result.model_copy(
        update={
            "outcome": Outcome(channel=channel, control_type=control_type),
            "unheld": unheld,
            "standing": standing,
        }
    )
