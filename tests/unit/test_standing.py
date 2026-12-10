"""A control, once ordered, stands (ADR 0015): the standing and the hold.

The standing is the strictest channel and the strictest control type given to any lower version of
a declaration, each in the current policy's order. ``hold`` raises a version's outcome to at least
it, each part separately, after ``decide``, and keeps the outcome it raised.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from portorium.decisions.engine import DecisionResult, decide, hold
from portorium.decisions.policy import Outcome, PolicyDocument
from portorium.decisions.standing import Given, Standing, standing_of
from tests.factories import SEED, SEED_ID, comparison, declaration, policy, rule

CURRENT = policy()
"""green < orange < red; none < documentary < scanner < physical."""
VISUAL = policy(
    channels=["green", "amber"],
    control_types=["visual", "xray"],
    signal_thresholds=[],
    random={"default_rate": 0.0, "channel": "amber", "control_type": "xray"},
)
"""An earlier policy whose codes the current one does not define, except ``green``."""
DOCUMENTARY_FIRST = policy(
    control_types=["documentary", "physical"],
    signal_thresholds=[],
    random={"default_rate": 0.0, "channel": "orange", "control_type": "documentary"},
)
"""A current policy whose default control type is ``documentary``."""


def given(
    version: int, channel: str, control_type: str, document: PolicyDocument = CURRENT
) -> Given:
    return Given(
        version=version,
        outcome=Outcome(channel=channel, control_type=control_type),
        policy=document,
    )


def held(since: int, channel: str, control_type: str, *warnings: str) -> Standing:
    return Standing(
        since_version=since, channel=channel, control_type=control_type, warnings=list(warnings)
    )


UNKNOWN_CHANNEL = (
    "Version 1 was given the channel 'amber', which the policy does not define: "
    "the standing takes its strictest channel, 'red'."
)
UNKNOWN_CONTROL = (
    "Version 1 was given the control type 'xray', which the policy does not define: "
    "the standing takes its strictest control type, 'physical'."
)

STANDINGS = [
    ("no-lower-version", [], CURRENT, None),
    ("default-gives-nothing", [given(1, "green", "none")], CURRENT, None),
    ("channel-only", [given(1, "orange", "none")], CURRENT, held(1, "orange", "none")),
    ("control-type-only", [given(1, "green", "scanner")], CURRENT, held(1, "green", "scanner")),
    ("both", [given(1, "red", "physical")], CURRENT, held(1, "red", "physical")),
    (
        "each-part-its-own-maximum",
        [given(1, "orange", "scanner"), given(2, "red", "documentary")],
        CURRENT,
        held(1, "red", "scanner"),
    ),
    (
        "lowered-0.1-history-keeps-the-maximum-over-every-lower-version",
        [given(1, "red", "physical"), given(2, "green", "none")],
        CURRENT,
        held(1, "red", "physical"),
    ),
    (
        "since-the-first-version-that-gave-something",
        [given(1, "green", "none"), given(2, "orange", "documentary"), given(3, "red", "none")],
        CURRENT,
        held(2, "red", "documentary"),
    ),
    (
        "lower-versions-in-any-order",
        [given(3, "red", "none"), given(2, "orange", "documentary"), given(1, "green", "none")],
        CURRENT,
        held(2, "red", "documentary"),
    ),
    (
        "default-at-its-own-policy-gives-nothing-even-unknown-to-the-current",
        [given(1, "green", "visual", VISUAL)],
        CURRENT,
        None,
    ),
    (
        "unknown-channel-gives-the-strictest-with-a-warning",
        [given(1, "amber", "visual", VISUAL)],
        CURRENT,
        held(1, "red", "none", UNKNOWN_CHANNEL),
    ),
    (
        "unknown-control-type-gives-the-strictest-with-a-warning",
        [given(1, "green", "xray", VISUAL)],
        CURRENT,
        held(1, "green", "physical", UNKNOWN_CONTROL),
    ),
    (
        "a-code-known-to-the-current-policy-takes-its-rank-there",
        [given(1, "orange", "documentary", CURRENT)],
        DOCUMENTARY_FIRST,
        held(1, "orange", "documentary"),
    ),
    (
        "a-code-that-is-the-current-default-raises-nothing",
        [given(1, "green", "documentary", CURRENT)],
        DOCUMENTARY_FIRST,
        None,
    ),
]


@pytest.mark.parametrize(
    ("lower", "current", "expected"),
    [case[1:] for case in STANDINGS],
    ids=[case[0] for case in STANDINGS],
)
def test_standing_is_the_strictest_each_lower_version_gave(
    lower: list[Given], current: PolicyDocument, expected: Standing | None
) -> None:
    assert standing_of(lower, current) == expected


def test_standing_of_a_code_neither_policy_defines_names_both_parts() -> None:
    lower = [given(1, "amber", "xray", VISUAL)]

    standing = standing_of(lower, CURRENT)

    assert standing == held(1, "red", "physical", UNKNOWN_CHANNEL, UNKNOWN_CONTROL)


# --- hold ------------------------------------------------------------------------------------

ALWAYS = comparison("hs.chapter", "equals", "64")


def decided(
    channel: str = "green", control_type: str = "none", **policy_overrides: Any
) -> DecisionResult:
    """A result whose outcome is ``channel`` / ``control_type``, from a rule (or nothing)."""
    rules = (
        []
        if (channel, control_type) == ("green", "none")
        else [rule("R-0000000001", ALWAYS, channel, control_type)]
    )
    document = policy(**policy_overrides)
    return decide(declaration(), rules, {}, document, SEED, SEED_ID)


def outcome(result: DecisionResult) -> tuple[str, str]:
    return result.outcome.channel, result.outcome.control_type


HOLDS = [
    ("raises-both", ("green", "none"), held(1, "red", "physical"), ("red", "physical")),
    (
        "raises-the-channel-only",
        ("green", "physical"),
        held(1, "orange", "none"),
        ("orange", "physical"),
    ),
    (
        "raises-the-control-type-only",
        ("red", "documentary"),
        held(1, "green", "physical"),
        ("red", "physical"),
    ),
    (
        "physical-never-becomes-documentary",
        ("orange", "documentary"),
        held(1, "orange", "physical"),
        ("orange", "physical"),
    ),
    (
        "a-stricter-outcome-is-kept",
        ("red", "physical"),
        held(1, "orange", "documentary"),
        ("red", "physical"),
    ),
]


@pytest.mark.parametrize(
    ("own", "standing", "expected"),
    [case[1:] for case in HOLDS],
    ids=[case[0] for case in HOLDS],
)
def test_hold_raises_each_part_to_at_least_the_standing(
    own: tuple[str, str], standing: Standing, expected: tuple[str, str]
) -> None:
    unheld = decided(*own)

    result = hold(unheld, standing, CURRENT)

    assert outcome(result) == expected
    assert result.unheld == unheld.outcome
    assert result.standing == standing


def test_hold_changes_nothing_but_the_outcome_and_what_it_records() -> None:
    unheld = decided()

    result = hold(unheld, held(1, "red", "physical"), CURRENT)

    untouched = set(DecisionResult.model_fields) - {"outcome", "unheld", "standing"}
    assert {name: getattr(result, name) for name in untouched} == {
        name: getattr(unheld, name) for name in untouched
    }
    assert result.baseline == Outcome(channel="green", control_type="none")
    assert result.basis.layer == "default"


def test_without_a_standing_hold_returns_the_result_as_it_is() -> None:
    unheld = decided("orange", "documentary")

    assert hold(unheld, None, CURRENT) is unheld


def test_a_result_no_standing_held_is_stored_as_before() -> None:
    """Decisions stored by 0.1 have neither key, and replay must give them byte for byte."""
    stored = decided("orange", "documentary").model_dump(mode="json")

    assert set(stored) == {
        "outcome",
        "baseline",
        "basis",
        "random",
        "rule_hits",
        "signals",
        "unavailable_signals",
        "warnings",
    }
    assert DecisionResult.model_validate(stored).model_dump(mode="json") == stored


def test_a_held_result_stores_the_standing_and_the_outcome_it_raised() -> None:
    result = hold(decided(), held(2, "red", "physical", "a warning"), CURRENT)

    stored = json.loads(result.model_dump_json())

    assert stored["outcome"] == {"channel": "red", "control_type": "physical"}
    assert stored["unheld"] == {"channel": "green", "control_type": "none"}
    assert stored["standing"] == {
        "since_version": 2,
        "channel": "red",
        "control_type": "physical",
        "warnings": ["a warning"],
    }
    assert DecisionResult.model_validate(stored) == result


def test_selection_is_not_sticky() -> None:
    """The draw is untouched: ``selected`` still means the draw is below this version's rate."""
    never = {"default_rate": 0.0, "channel": "orange", "control_type": "documentary"}
    unheld = decided(random=never)

    result = hold(unheld, held(1, "orange", "documentary"), CURRENT)

    assert result.random == unheld.random
    assert result.random.selected is False
