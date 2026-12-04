"""Composition cases that a mutation run showed were unpinned."""

from __future__ import annotations

from typing import Any

from portorium.decisions.engine import DecisionResult, decide
from portorium.rules.models import EffectiveRule
from tests.factories import SEED, SEED_ID, comparison, declaration, line, policy, rule

ALWAYS = comparison("hs.chapter", "equals", "64")
SELECT_ALL = 1.0


def _decide(
    rules: list[EffectiveRule] | None = None,
    signals: dict[str, float] | None = None,
    policy_overrides: dict[str, Any] | None = None,
    **declared: Any,
) -> DecisionResult:
    document = policy(**(policy_overrides or {}))
    return decide(declaration(**declared), rules or [], signals or {}, document, SEED, SEED_ID)


def _threshold(signal: str, at_least: float, channel: str, control_type: str) -> dict[str, Any]:
    return {
        "signal": signal,
        "at_least": at_least,
        "channel": channel,
        "control_type": control_type,
    }


def test_hit_with_a_known_channel_and_unknown_control_type_is_set_aside_with_a_warning() -> None:
    odd = rule("R-ODD", ALWAYS, channel="red", control_type="sniffer_dog")
    sound = rule("R-OK", ALWAYS, channel="orange", control_type="scanner")

    result = _decide([odd, sound])

    assert (result.outcome.channel, result.outcome.control_type) == ("orange", "scanner")
    assert result.basis.rule_ids == ["R-OK"]
    assert [hit.rule_id for hit in result.rule_hits] == ["R-ODD", "R-OK"]
    assert result.warnings == [
        "Rule R-ODD v1 fired but recommends 'red/sniffer_dog', "
        "which the active policy does not define."
    ]


def test_mandatory_hit_outside_the_vocabulary_sets_no_floor() -> None:
    odd = rule("R-ODD", ALWAYS, channel="red", control_type="sniffer_dog", mandatory=True)

    result = _decide([odd])

    assert (result.outcome.channel, result.outcome.control_type) == ("green", "none")
    assert result.basis.layer == "default"
    assert len(result.warnings) == 1


def test_strictest_control_wins_among_several_thresholds_met_at_one_channel() -> None:
    thresholds = [
        _threshold("ml-scorer.p_fraud", 0.5, "red", "documentary"),
        _threshold("anomaly.score", 0.5, "red", "physical"),
        _threshold("docs.mismatch", 0.5, "red", "scanner"),
        _threshold("never.met", 0.99, "red", "physical"),
    ]
    signals = {
        "ml-scorer.p_fraud": 0.9,
        "anomaly.score": 0.5,
        "docs.mismatch": 0.7,
        "never.met": 0.1,
    }

    result = _decide(signals=signals, policy_overrides={"signal_thresholds": thresholds})

    assert (result.outcome.channel, result.outcome.control_type) == ("red", "physical")
    assert result.basis.layer == "signals"
    assert result.basis.signals == ["anomaly.score", "docs.mismatch", "ml-scorer.p_fraud"]


def test_threshold_is_met_at_exactly_its_value_and_not_just_below() -> None:
    thresholds = [_threshold("ml-scorer.p_fraud", 0.7, "red", "physical")]

    at = _decide(
        signals={"ml-scorer.p_fraud": 0.7}, policy_overrides={"signal_thresholds": thresholds}
    )
    below = _decide(
        signals={"ml-scorer.p_fraud": 0.6999}, policy_overrides={"signal_thresholds": thresholds}
    )

    assert at.outcome.channel == "red"
    assert below.outcome.channel == "green"


def _sampled(segment_by: list[str], rates: dict[str, float], **declared: Any) -> DecisionResult:
    random = {
        "default_rate": 0.0,
        "segment_by": segment_by,
        "rates": rates,
        "channel": "orange",
        "control_type": "documentary",
    }
    return _decide(policy_overrides={"random": random}, **declared)


def test_segment_rate_can_be_keyed_by_regime_code() -> None:
    in_segment = _sampled(["regime_code"], {"IM4": SELECT_ALL})
    other_regime = _sampled(["regime_code"], {"IM4": SELECT_ALL}, regime_code="EX1")

    assert (in_segment.random.segment, in_segment.random.selected) == ("IM4", True)
    assert in_segment.outcome.channel == "orange"
    assert (other_regime.random.segment, other_regime.random.selected) == ("EX1", False)


def test_declaration_without_a_regime_code_falls_in_the_dash_segment() -> None:
    result = _sampled(["office", "regime_code"], {"NBO:-": SELECT_ALL}, regime_code=None)

    assert (result.random.segment, result.random.rate, result.random.selected) == (
        "NBO:-",
        SELECT_ALL,
        True,
    )


def test_segment_rate_can_be_keyed_by_the_dominant_lines_chapter() -> None:
    lines = [
        line(1, hs_code="64039900", customs_value="10"),
        line(2, hs_code="85171200", customs_value="9000"),
    ]

    electronics = _sampled(["hs_chapter"], {"85": SELECT_ALL}, line_items=lines)
    footwear = _sampled(["hs_chapter"], {"85": SELECT_ALL})

    assert (electronics.random.segment, electronics.random.selected) == ("85", True)
    assert (footwear.random.segment, footwear.random.selected) == ("64", False)
