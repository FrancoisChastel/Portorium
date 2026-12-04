from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.decisions.engine import DecisionResult, decide
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.sampler import uniform_draw
from portorium.rules.models import EffectiveRule
from tests.factories import SEED, SEED_ID, comparison, declaration, policy, policy_payload, rule

ALWAYS = comparison("hs.chapter", "equals", "64")
ALWAYS_SELECTED = {"default_rate": 1.0, "channel": "orange", "control_type": "documentary"}


def run(
    rules: list[EffectiveRule] | None = None,
    signals: dict[str, float] | None = None,
    policy_doc: PolicyDocument | None = None,
    **declaration_overrides: Any,
) -> DecisionResult:
    return decide(
        declaration(**declaration_overrides),
        rules or [],
        signals or {},
        policy_doc or policy(),
        SEED,
        SEED_ID,
    )


def test_nothing_fires_gives_the_default_outcome() -> None:
    result = run(signals={"ml-scorer.p_fraud": 0.1})
    assert (result.outcome.channel, result.outcome.control_type) == ("green", "none")
    assert result.basis.layer == "default"
    assert result.baseline == result.outcome


def test_strictest_channel_wins_and_strictest_control_within_it() -> None:
    rules = [
        rule("R-ORANGE", ALWAYS, "orange", "scanner"),
        rule("R-RED-DOC", ALWAYS, "red", "documentary"),
        rule("R-RED-PHYS", ALWAYS, "red", "physical"),
    ]
    result = run(rules)
    assert (result.outcome.channel, result.outcome.control_type) == ("red", "physical")
    assert result.basis.layer == "rules"
    assert result.basis.rule_ids == ["R-RED-DOC", "R-RED-PHYS"]
    assert len(result.rule_hits) == 3


def test_rule_hit_takes_precedence_over_signal_at_the_same_channel() -> None:
    result = run([rule("R-RED", ALWAYS, "red", "documentary")], {"ml-scorer.p_fraud": 0.95})
    assert (result.outcome.channel, result.outcome.control_type) == ("red", "documentary")
    assert result.basis.layer == "rules"


def test_high_signal_outranks_a_lower_channel_rule_hit() -> None:
    result = run([rule("R-ORANGE", ALWAYS, "orange", "scanner")], {"ml-scorer.p_fraud": 0.7})
    assert (result.outcome.channel, result.outcome.control_type) == ("red", "physical")
    assert result.basis.layer == "signals"
    assert result.basis.signals == ["ml-scorer.p_fraud"]


def test_signals_are_never_averaged() -> None:
    thresholds = policy_payload()["signal_thresholds"] + [
        {"signal": "anomaly.score", "at_least": 0.6, "channel": "orange", "control_type": "scanner"}
    ]
    result = run(
        signals={"ml-scorer.p_fraud": 0.05, "anomaly.score": 0.9},
        policy_doc=policy(signal_thresholds=thresholds),
    )
    assert (result.outcome.channel, result.outcome.control_type) == ("orange", "scanner")


def test_missing_signal_is_reported_not_assumed() -> None:
    result = run()
    assert result.unavailable_signals == ["ml-scorer.p_fraud"]
    assert result.outcome.channel == "green"


def test_mandatory_rule_sets_a_control_floor_on_a_stricter_channel() -> None:
    rules = [
        rule("R-MANDATORY", ALWAYS, "orange", "scanner", mandatory=True),
        rule("R-RED", ALWAYS, "red", "documentary"),
    ]
    result = run(rules)
    assert (result.outcome.channel, result.outcome.control_type) == ("red", "scanner")


def test_rule_outside_the_policy_vocabulary_is_flagged_not_silently_dropped() -> None:
    result = run([rule("R-BLUE", ALWAYS, "blue", "documentary")])
    assert result.outcome.channel == "green"
    assert len(result.rule_hits) == 1
    assert "R-BLUE" in result.warnings[0]


def test_random_selection_raises_a_green_declaration_and_keeps_the_baseline() -> None:
    result = run(policy_doc=policy(random=ALWAYS_SELECTED))
    assert result.random.selected
    assert result.random.segment == "NBO:import"
    assert result.random.seed_id == SEED_ID
    assert (result.baseline.channel, result.baseline.control_type) == ("green", "none")
    assert (result.outcome.channel, result.outcome.control_type) == ("orange", "documentary")


def test_random_selection_never_lowers_a_stricter_outcome() -> None:
    result = run([rule("R-RED", ALWAYS, "red", "none")], policy_doc=policy(random=ALWAYS_SELECTED))
    assert (result.outcome.channel, result.outcome.control_type) == ("red", "documentary")
    assert result.baseline.control_type == "none"


def test_random_selection_never_lowers_a_mandatory_control_type() -> None:
    mandatory = rule("R-MANDATORY", ALWAYS, "green", "physical", mandatory=True)
    result = run([mandatory], policy_doc=policy(random=ALWAYS_SELECTED))
    assert (result.baseline.channel, result.baseline.control_type) == ("green", "physical")
    assert (result.outcome.channel, result.outcome.control_type) == ("orange", "physical")


def test_rule_hit_on_the_default_channel_is_named_as_the_basis() -> None:
    result = run([rule("R-GREEN-DOC", ALWAYS, "green", "documentary")])
    assert (result.outcome.channel, result.outcome.control_type) == ("green", "documentary")
    assert result.basis.layer == "rules"
    assert result.basis.rule_ids == ["R-GREEN-DOC"]


def test_segment_rate_overrides_the_default_rate() -> None:
    random = {
        "default_rate": 0.0,
        "rates": {"NBO:import": 1.0},
        "channel": "orange",
        "control_type": "documentary",
    }
    assert run(policy_doc=policy(random=random)).random.selected
    assert not run(policy_doc=policy(random=random), office="MBA").random.selected


def test_draw_is_deterministic_uniform_and_stable_across_amendments() -> None:
    draws = [uniform_draw(SEED, f"D-{index}") for index in range(4000)]
    assert all(0.0 <= draw < 1.0 for draw in draws)
    assert 0.04 < sum(draw < 0.05 for draw in draws) / len(draws) < 0.06
    assert uniform_draw(SEED, "D-1") == uniform_draw(SEED, "D-1")
    assert uniform_draw(SEED, "D-1") != uniform_draw(b"x" * 32, "D-1")
    assert run(version=1).random.draw == run(version=2).random.draw


def test_short_seed_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least 32 bytes"):
        uniform_draw(b"short", "D-1")


@pytest.mark.parametrize(
    "overrides",
    [
        {"channels": ["green", "green"]},
        {"channels": ["green"]},
        {"random": {"default_rate": 0.1, "channel": "green", "control_type": "none"}},
        {"random": {"default_rate": 0.1, "channel": "blue", "control_type": "none"}},
        {"random": {"default_rate": 1.5, "channel": "orange", "control_type": "none"}},
        {
            "signal_thresholds": [
                {"signal": "a-b.c", "at_least": 0.5, "channel": "orange", "control_type": "x-ray"}
            ]
        },
        {
            "signal_thresholds": [
                {"signal": "no_dot", "at_least": 0.5, "channel": "orange", "control_type": "none"}
            ]
        },
    ],
)
def test_inconsistent_policy_is_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        policy(**overrides)
