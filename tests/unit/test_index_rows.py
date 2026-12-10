from __future__ import annotations

import copy
import dataclasses
from datetime import timedelta

import pytest
from pydantic import ValidationError

from portorium.canonical import digest
from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument, SignalThreshold
from portorium.decisions.standing import Standing
from portorium.index.rows import INDEX_VERSION, IndexRows, index_rows, rule_set_of
from tests.decision_variants import (
    BASE_POLICY,
    DECIDED_AT,
    VARIANT_NAMES,
    VARIANT_POLICIES,
    stored_decision,
    variants,
)
from tests.factories import declaration


def _variant(name: str) -> Decision:
    return variants()[VARIANT_NAMES.index(name)]


def _thresholds(decision: Decision) -> list[SignalThreshold]:
    document = PolicyDocument.model_validate(VARIANT_POLICIES[decision.policy_version])
    return document.signal_thresholds


def _rows(name: str) -> IndexRows:
    decision = _variant(name)
    return index_rows(decision, _thresholds(decision))


def _scores(name: str) -> list[tuple[object, ...]]:
    return [
        (row.position, row.plugin_id, row.signal, row.score, row.call_status, row.threshold_met)
        for row in _rows(name).signal_scores
    ]


def test_rule_set_is_keyed_by_its_members_whatever_their_order() -> None:
    forward = rule_set_of([{"rule_id": "R-A", "version": 2}, {"rule_id": "R-B", "version": 1}])
    backward = rule_set_of([{"rule_id": "R-B", "version": 1}, {"rule_id": "R-A", "version": 2}])

    assert forward == backward
    assert forward.rules == [{"rule_id": "R-A", "version": 2}, {"rule_id": "R-B", "version": 1}]
    assert forward.id == digest(forward.rules)


def test_another_version_of_a_member_is_another_rule_set() -> None:
    first = rule_set_of([{"rule_id": "R-A", "version": 1}])
    second = rule_set_of([{"rule_id": "R-A", "version": 2}])

    assert first.id != second.id


def test_decisions_that_evaluated_the_same_rules_share_one_rule_set() -> None:
    one = _rows("rule-hit-with-mandatory-floor").rule_set
    other = _rows("same-rule-set-in-another-order").rule_set

    assert one == other
    assert [member["rule_id"] for member in one.rules] == ["R-FLOOR", "R-NEVER"]


def test_decision_that_evaluated_no_rule_has_the_empty_rule_set() -> None:
    rows = _rows("default-without-plugins")

    assert rows.rule_set.rules == []
    assert rows.fact.rule_set_id == digest([])


def test_facts_repeat_what_the_stored_result_says() -> None:
    decision = _variant("random-selection")

    fact = index_rows(decision, _thresholds(decision)).fact

    result = decision.result
    assert dataclasses.asdict(fact) == {
        "decision_id": decision.id,
        "declaration_id": "D-VAR-0009",
        "declaration_version": 1,
        "decided_at": DECIDED_AT + timedelta(hours=9),
        "policy_version": decision.policy_version,
        "rule_set_id": rule_set_of(decision.evaluated_rules).id,
        "segment": "NBO:import",
        "rate": 1.0,
        "selected": True,
        "baseline_channel": "orange",
        "baseline_control_type": "scanner",
        "channel": "orange",
        "control_type": "scanner",
        "basis_layer": "rules",
        "index_version": INDEX_VERSION,
        "standing_since_version": None,
    }
    assert (fact.channel, fact.control_type) == (
        result["outcome"]["channel"],
        result["outcome"]["control_type"],
    )


def test_fact_records_the_segment_and_rate_the_draw_used() -> None:
    fact = _rows("random-selection-by-segment").fact

    assert (fact.segment, fact.rate, fact.selected) == ("NBO:import:64", 1.0, True)
    assert (fact.baseline_channel, fact.channel, fact.basis_layer) == ("green", "red", "default")


def test_every_rule_hit_is_a_row_including_one_outside_the_policy() -> None:
    floor = _rows("red-rule-over-a-mandatory-floor").rule_hits
    outside = _rows("rule-hit-outside-the-policy").rule_hits

    assert [(h.rule_id, h.version, h.channel, h.control_type, h.mandatory) for h in floor] == [
        ("R-FLOOR", 1, "orange", "scanner", True),
        ("R-RED", 3, "red", "documentary", False),
    ]
    assert [(h.rule_id, h.channel) for h in outside] == [("R-PURPLE", "purple")]


def test_rule_that_did_not_fire_is_in_the_rule_set_but_not_a_hit() -> None:
    rows = _rows("rule-hit-with-mandatory-floor")

    assert [hit.rule_id for hit in rows.rule_hits] == ["R-FLOOR"]
    assert {member["rule_id"] for member in rows.rule_set.rules} == {"R-FLOOR", "R-NEVER"}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("default-without-plugins", [(0, "ml-scorer", "ml-scorer.p_fraud", None, None, False)]),
        ("score-at-a-threshold", [(0, "ml-scorer", "ml-scorer.p_fraud", 0.4, "ok", True)]),
        ("score-below-every-threshold", [(0, "ml-scorer", "ml-scorer.p_fraud", 0.1, "ok", False)]),
        (
            "failed-call-for-an-expected-signal",
            [(0, "ml-scorer", "ml-scorer.p_fraud", None, "timeout", False)],
        ),
        (
            "failed-call-no-threshold-expects",
            [
                (0, "geo-checker", None, None, "error", False),
                (1, "ml-scorer", "ml-scorer.p_fraud", None, "invalid_response", False),
            ],
        ),
        (
            "score-no-threshold-uses",
            [
                (0, "ml-scorer", "ml-scorer.p_fraud", 0.45, "ok", True),
                (1, "value-outlier", "value-outlier.low_value_per_kg", 0.9, "ok", False),
            ],
        ),
    ],
)
def test_signal_rows_cover_every_score_every_expected_signal_and_every_call(
    name: str, expected: list[tuple[object, ...]]
) -> None:
    assert _scores(name) == expected


def test_threshold_met_is_judged_against_the_decisions_own_policy() -> None:
    decision = _variant("score-no-threshold-uses")

    with_policy = index_rows(decision, _thresholds(decision))
    without_thresholds = index_rows(decision, [])

    assert [row.threshold_met for row in with_policy.signal_scores] == [True, False]
    assert [row.threshold_met for row in without_thresholds.signal_scores] == [False, False]


def test_rows_depend_on_the_stored_values_only() -> None:
    decision = _variant("score-at-a-threshold")
    before = copy.deepcopy(decision.result)

    first = index_rows(decision, _thresholds(decision))
    again = index_rows(decision, _thresholds(decision))

    assert first == again
    assert decision.result == before


def test_every_row_names_its_decision() -> None:
    for decision in variants():
        rows = index_rows(decision, _thresholds(decision))
        named = {rows.fact.decision_id}
        named |= {hit.decision_id for hit in rows.rule_hits}
        named |= {score.decision_id for score in rows.signal_scores}
        assert named == {decision.id}
        assert decision.policy_version >= BASE_POLICY


def test_threshold_met_means_any_threshold_of_the_policy_on_that_signal() -> None:
    two = PolicyDocument.model_validate(
        VARIANT_POLICIES[BASE_POLICY]
        | {
            "signal_thresholds": [
                {
                    "signal": "ml-scorer.p_fraud",
                    "at_least": 0.4,
                    "channel": "orange",
                    "control_type": "documentary",
                },
                {
                    "signal": "ml-scorer.p_fraud",
                    "at_least": 0.8,
                    "channel": "red",
                    "control_type": "physical",
                },
            ]
        }
    )
    between = _variant("score-no-threshold-uses")
    below = _variant("score-below-every-threshold")

    met_between = [
        row.threshold_met for row in index_rows(between, two.signal_thresholds).signal_scores
    ]
    met_below = [
        row.threshold_met for row in index_rows(below, two.signal_thresholds).signal_scores
    ]

    assert met_between == [True, False]
    assert met_below == [False]


def test_keys_the_derivation_does_not_use_are_ignored() -> None:
    decision = _variant("score-no-threshold-uses")
    plain = index_rows(decision, _thresholds(decision))
    decision.result = decision.result | {"added_by_a_later_engine": [1, 2]}
    decision.plugin_calls = [
        {"plugin_id": call["plugin_id"], "status": call["status"], "extra": True}
        for call in decision.plugin_calls
    ]
    decision.evaluated_rules = [{"rule_id": "R-A", "version": 1, "note": "x"}]

    extended = index_rows(decision, _thresholds(decision))

    assert extended.fact == dataclasses.replace(plain.fact, rule_set_id=extended.rule_set.id)
    assert extended.signal_scores == plain.signal_scores
    assert extended.rule_set.rules == [{"rule_id": "R-A", "version": 1}]


@pytest.mark.parametrize(
    "result",
    [{}, {"random": "not an object"}],
    ids=["empty", "wrong-shape"],
)
def test_unreadable_result_is_refused(result: dict[str, object]) -> None:
    decision = _variant("default-without-plugins")
    decision.result = result

    with pytest.raises(ValidationError):
        index_rows(decision, _thresholds(decision))


def test_a_stored_index_version_is_derived_with_that_version() -> None:
    decision = _variant("random-selection")

    current = index_rows(decision, _thresholds(decision))
    explicit = index_rows(decision, _thresholds(decision), version=2)
    first = index_rows(decision, _thresholds(decision), version=1)

    assert current == explicit
    assert current.fact.index_version == INDEX_VERSION == 2
    assert first.fact.index_version == 1
    assert dataclasses.replace(first.fact, index_version=2) == current.fact
    assert (first.rule_set, first.rule_hits, first.signal_scores) == (
        current.rule_set,
        current.rule_hits,
        current.signal_scores,
    )


def _held() -> Decision:
    """Version 2 of a declaration amended out of what version 1 was controlled for."""
    standing = Standing(since_version=1, channel="orange", control_type="scanner")
    subject = declaration(declaration_id="D-HELD", version=2)
    return stored_decision(
        "00000000-0000-0000-0000-00000000held", subject=subject, standing=standing
    )


def test_a_held_decision_records_the_version_its_control_stands_since() -> None:
    decision = _held()

    fact = index_rows(decision, _thresholds(decision)).fact

    assert (fact.standing_since_version, fact.index_version) == (1, 2)
    assert (fact.channel, fact.control_type) == ("orange", "scanner")
    assert (fact.baseline_channel, fact.baseline_control_type) == ("green", "none")
    assert index_rows(decision, _thresholds(decision)).rule_hits == ()


def test_a_decision_without_a_standing_records_none() -> None:
    assert _rows("amendment").fact.standing_since_version is None


def test_index_version_1_records_no_standing() -> None:
    decision = _held()

    fact = index_rows(decision, _thresholds(decision), version=1).fact

    assert (fact.standing_since_version, fact.index_version) == (None, 1)
