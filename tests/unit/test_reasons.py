"""The reasons an officer is given, computed from a stored result and its policy (ADR 0013).

They name what called for a control, never what it recommended, so nothing in them depends on
whether the random control group raised the outcome.
"""

from __future__ import annotations

from typing import Any

from portorium.decisions.engine import DecisionResult, decide
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.reasons import RuleReason, SignalReason, StandingReason, reasons_for
from portorium.decisions.standing import Standing
from portorium.rules.models import RuleHit, Trigger
from tests.factories import SEED, SEED_ID, comparison, declaration, policy, rule

CHAPTER_64 = Trigger(field="hs.chapter", op="equals", expected="64", actual="64")


def hit(rule_id: str = "R-0000000001", **overrides: Any) -> RuleHit:
    base: dict[str, Any] = {
        "rule_id": rule_id,
        "version": 2,
        "title": f"Rule {rule_id}",
        "channel": "orange",
        "control_type": "documentary",
        "mandatory": False,
        "triggers": [CHAPTER_64],
    }
    return RuleHit(**(base | overrides))


def test_rule_hit_becomes_a_reason_with_its_triggers_and_without_its_recommendation() -> None:
    (reason,) = reasons_for([hit()], {}, policy())

    assert reason == RuleReason(
        rule_id="R-0000000001", version=2, title="Rule R-0000000001", triggers=[CHAPTER_64]
    )
    assert reason.model_dump(mode="json") == {
        "kind": "rule",
        "rule_id": "R-0000000001",
        "version": 2,
        "title": "Rule R-0000000001",
        "triggers": [{"field": "hs.chapter", "op": "equals", "expected": "64", "actual": "64"}],
    }


def test_hits_that_differ_only_in_what_they_recommend_give_the_same_reason() -> None:
    hits = [
        hit(channel="green", control_type="none"),
        hit(channel="orange", control_type="documentary", mandatory=True),
        hit(channel="red", control_type="physical"),
    ]

    given = [reasons_for([one], {}, policy()) for one in hits]

    assert given[0] == given[1] == given[2]


def test_rule_hit_outside_the_policy_vocabulary_is_not_a_reason() -> None:
    hits = [hit("R-UNKNOWN01", channel="purple"), hit("R-UNKNOWN02", control_type="x_ray")]

    assert reasons_for(hits, {}, policy()) == []


def test_rule_reasons_keep_the_order_the_hits_were_stored_in() -> None:
    hits = [hit("R-0000000001"), hit("R-0000000002", channel="red"), hit("R-0000000003")]

    given = reasons_for(hits, {}, policy())

    assert [reason.rule_id for reason in given if isinstance(reason, RuleReason)] == [
        "R-0000000001",
        "R-0000000002",
        "R-0000000003",
    ]


def test_met_threshold_names_the_signal_its_service_and_the_score() -> None:
    (reason,) = reasons_for([], {"ml-scorer.p_fraud": 0.4}, policy())

    assert reason == SignalReason(signal="ml-scorer.p_fraud", plugin_id="ml-scorer", score=0.4)
    assert reason.model_dump(mode="json") == {
        "kind": "signal",
        "signal": "ml-scorer.p_fraud",
        "plugin_id": "ml-scorer",
        "score": 0.4,
    }


def test_signal_below_every_threshold_absent_or_without_threshold_is_not_a_reason() -> None:
    assert reasons_for([], {"ml-scorer.p_fraud": 0.39}, policy()) == []
    assert reasons_for([], {}, policy()) == []
    assert reasons_for([], {"value-outlier.low_value_per_kg": 1.0}, policy()) == []


def test_signal_that_meets_several_thresholds_is_one_reason() -> None:
    """The example policy has two thresholds on ``ml-scorer.p_fraud``. Two entries would tell
    the officer that the score passed the stricter one."""
    given = reasons_for([], {"ml-scorer.p_fraud": 0.95}, policy())

    assert given == [SignalReason(signal="ml-scorer.p_fraud", plugin_id="ml-scorer", score=0.95)]


def test_rules_come_first_then_signals_by_name() -> None:
    thresholds = [
        {"signal": name, "at_least": 0.5, "channel": "orange", "control_type": "documentary"}
        for name in ("zeta-scorer.p", "alpha-scorer.p")
    ]
    signals = {"zeta-scorer.p": 0.9, "alpha-scorer.p": 0.6}

    given = reasons_for([hit()], signals, policy(signal_thresholds=thresholds))

    assert [reason.kind for reason in given] == ["rule", "signal", "signal"]
    assert [reason.signal for reason in given if isinstance(reason, SignalReason)] == [
        "alpha-scorer.p",
        "zeta-scorer.p",
    ]


def _stored(rate: float) -> tuple[DecisionResult, PolicyDocument]:
    """A result as the store gives it back, with its policy, for a declaration a red rule fires
    on and a signal meets a threshold for."""
    random = {"default_rate": rate, "channel": "orange", "control_type": "documentary"}
    document = policy(random=random)
    result = decide(
        declaration(),
        [rule("R-0000000001", comparison("hs.chapter", "equals", "64"), "red", "physical")],
        {"ml-scorer.p_fraud": 0.5},
        document,
        SEED,
        SEED_ID,
    )
    return DecisionResult.model_validate(result.model_dump(mode="json")), document


def test_reasons_are_the_same_whether_or_not_the_random_draw_selected_the_declaration() -> None:
    (selected, selected_policy), (not_selected, other_policy) = _stored(1.0), _stored(0.0)
    assert (selected.random.selected, not_selected.random.selected) == (True, False)
    assert selected.outcome == not_selected.outcome

    given = reasons_for(selected.rule_hits, selected.signals, selected_policy)
    other = reasons_for(not_selected.rule_hits, not_selected.signals, other_policy)

    assert given == other
    assert [reason.kind for reason in given] == ["rule", "signal"]


def test_a_standing_is_the_last_reason_and_names_only_the_version_it_stands_since() -> None:
    """ADR 0015: neither what the standing holds nor whether it raised the outcome."""
    standing = Standing(since_version=3, channel="red", control_type="physical")

    reasons = reasons_for([hit()], {"ml-scorer.p_fraud": 0.5}, policy(), standing)

    assert [reason.kind for reason in reasons] == ["rule", "signal", "standing"]
    assert reasons[-1] == StandingReason(since_version=3)
    assert reasons[-1].model_dump(mode="json") == {"kind": "standing", "since_version": 3}


def test_without_a_standing_there_is_no_standing_reason() -> None:
    assert reasons_for([], {}, policy(), None) == []
