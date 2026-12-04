"""Compose independent risk signals into one channel decision.

Signals are composed, never averaged. Working from the strictest channel down,
the first channel that anything calls for wins; within a channel, rule hits
take precedence over plugin signal thresholds. The random control group is
drawn independently of every other layer and applied last, with the outcome
that would otherwise have been reached kept as the ``baseline``.

This module is pure: the same inputs always produce the same result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from portorium.decisions.policy import Outcome, PolicyDocument
from portorium.decisions.sampler import RandomDraw, sample
from portorium.declarations.models import Declaration
from portorium.rules.evaluator import evaluate_rules
from portorium.rules.models import EffectiveRule, RuleHit

Layer = Literal["rules", "signals", "default"]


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
            if threshold.channel == channel
            and (score := signals.get(threshold.signal)) is not None
            and score >= threshold.at_least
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
