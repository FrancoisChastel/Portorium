from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from portorium.decisions.policy import PolicyDocument
from tests.factories import policy, policy_payload


def _random(**overrides: Any) -> dict[str, Any]:
    base = {"default_rate": 0.0, "channel": "orange", "control_type": "documentary"}
    return base | overrides


@pytest.mark.parametrize(
    ("segment_by", "rates"),
    [
        (["office", "flow"], {"NBO:import": 0.1, "MBA:transit": 0.2}),
        (["flow"], {"export": 0.5}),
        (["office", "flow", "regime_code"], {"NBO:import:-": 0.1, "NBO:import:IM4": 0.3}),
        (["hs_chapter", "office"], {"64:NBO": 1.0}),
        (["office"], {}),
    ],
)
def test_rate_keys_that_name_a_real_segment_are_accepted(
    segment_by: list[str], rates: dict[str, float]
) -> None:
    document = policy(random=_random(segment_by=segment_by, rates=rates))

    assert document.random.rates == rates


@pytest.mark.parametrize(
    ("segment_by", "key", "fragment"),
    [
        (["office", "flow"], "NBO", "2 colon-separated parts"),
        (["office", "flow"], "NBO:import:IM4", "2 colon-separated parts"),
        (["office"], "NBO:import", "1 colon-separated part"),
        (["office", "flow"], "NBO:imports", "flow"),
        (["office", "flow"], "import:NBO", "flow"),
        (["office", "flow"], "NBO:Import", "flow"),
        (["office", "flow"], ":import", "empty"),
        (["hs_chapter"], "6403", "hs_chapter"),
        (["hs_chapter"], "sixty", "hs_chapter"),
    ],
    ids=[
        "too-few-parts",
        "too-many-parts",
        "extra-part",
        "misspelt-flow",
        "swapped-order",
        "flow-case",
        "empty-part",
        "heading-not-chapter",
        "chapter-not-digits",
    ],
)
def test_mistyped_rate_key_is_rejected_instead_of_falling_back_to_the_default_rate(
    segment_by: list[str], key: str, fragment: str
) -> None:
    with pytest.raises(ValidationError, match=fragment):
        policy(random=_random(segment_by=segment_by, rates={key: 0.5}))


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        (
            {"control_types": ["none", "documentary", "documentary", "scanner", "physical"]},
            "duplicates",
        ),
        (
            {"random": _random(control_type="xray")},
            "unknown control type 'xray'",
        ),
        (
            {
                "signal_thresholds": [
                    {
                        "signal": "ml-scorer.p_fraud",
                        "at_least": 0.5,
                        "channel": "red",
                        "control_type": "sniffer_dog",
                    }
                ]
            },
            "unknown control type 'sniffer_dog'",
        ),
        ({"control_types": []}, "control_types"),
    ],
    ids=[
        "duplicate-control-type",
        "random-control-type",
        "threshold-control-type",
        "no-control-type",
    ],
)
def test_control_type_vocabulary_is_checked(overrides: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError, match=fragment):
        PolicyDocument.model_validate(policy_payload(**overrides))


def test_vocabulary_ranks_and_default_outcome() -> None:
    document = policy()

    assert (document.default_outcome.channel, document.default_outcome.control_type) == (
        "green",
        "none",
    )
    assert document.control_rank("physical") > document.control_rank("scanner")
    assert document.knows("red", "physical")
    assert not document.knows("red", "xray")
    assert not document.knows("purple", "physical")


@pytest.mark.parametrize(
    ("signals", "met"),
    [
        ({"ml-scorer.p_fraud": 0.7}, True),
        ({"ml-scorer.p_fraud": 0.95}, True),
        ({"ml-scorer.p_fraud": 0.69}, False),
        ({"other-plugin.p_fraud": 0.99}, False),
        ({}, False),
    ],
    ids=["at-the-level", "above", "below", "another-signal", "absent"],
)
def test_threshold_is_met_from_its_level_up_and_never_by_an_absent_signal(
    signals: dict[str, float], met: bool
) -> None:
    threshold = policy().signal_thresholds[0]

    assert threshold.at_least == 0.7
    assert threshold.met_by(signals) is met
