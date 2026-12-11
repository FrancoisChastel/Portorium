"""Which version an inspection opens on, which decision it follows, and since when it waits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from portorium.decisions.policy import PolicyDocument
from portorium.inspections.controlling import (
    Version,
    controlled,
    controlling,
    first_controlled,
    inspection_status,
    latest,
)
from tests.factories import policy

T0 = datetime(2026, 6, 15, tzinfo=UTC)
POLICY = policy()
VISUAL = policy(
    channels=["green", "orange"],
    control_types=["visual", "documentary"],
    signal_thresholds=[],
    random={"default_rate": 0.0, "channel": "orange", "control_type": "visual"},
)


def _version(
    number: int, channel: str, control_type: str, document: PolicyDocument = POLICY
) -> Version:
    return Version(
        decision_id=f"d{number}",
        version=number,
        decided_at=T0 + timedelta(hours=number),
        channel=channel,
        control_type=control_type,
        policy=document,
    )


CASES = [
    # versions as (channel, control type); latest, controlling, first controlled
    ("one-green", [("green", "none")], "d1", "d1", None),
    ("one-red", [("red", "physical")], "d1", "d1", "d1"),
    ("red-then-green", [("red", "physical"), ("green", "none")], "d2", "d1", "d1"),
    ("green-then-red", [("green", "none"), ("red", "physical")], "d2", "d2", "d2"),
    ("tie-goes-to-latest", [("orange", "documentary"), ("orange", "scanner")], "d2", "d2", "d1"),
    (
        "orange-red-orange",
        [("orange", "documentary"), ("red", "physical"), ("orange", "scanner")],
        "d3",
        "d2",
        "d1",
    ),
    ("channel-without-control", [("orange", "none")], "d1", "d1", None),
]


@pytest.mark.parametrize(
    ("outcomes", "newest", "strictest", "since"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_latest_strictest_and_first_controlled(
    outcomes: list[tuple[str, str]], newest: str, strictest: str, since: str | None
) -> None:
    versions = [_version(n, *outcome) for n, outcome in enumerate(outcomes, start=1)]

    first = first_controlled(versions)

    assert (latest(versions).decision_id, controlling(versions).decision_id) == (newest, strictest)
    assert (None if first is None else first.decision_id) == since


@pytest.mark.parametrize(
    ("channel", "control_type", "document", "expected"),
    [
        ("orange", "documentary", POLICY, True),
        ("green", "none", POLICY, False),
        ("orange", "none", POLICY, False),
        ("orange", "visual", VISUAL, False),
        ("orange", "documentary", VISUAL, True),
    ],
    ids=["control", "default", "none", "policy-default", "other-policy-control"],
)
def test_a_control_outcome_is_neither_the_policy_default_nor_none(
    channel: str, control_type: str, document: PolicyDocument, expected: bool
) -> None:
    assert controlled(_version(1, channel, control_type, document)) is expected


@pytest.mark.parametrize(
    ("after", "since"), [(0, "d1"), (1, "d3"), (2, "d3"), (3, "d4"), (4, None)]
)
def test_after_a_report_a_declaration_waits_since_its_next_controlled_version(
    after: int, since: str | None
) -> None:
    outcomes = [("red", "physical"), ("green", "none"), ("orange", "scanner"), ("red", "physical")]
    versions = [_version(n, *outcome) for n, outcome in enumerate(outcomes, start=1)]

    first = first_controlled(versions, after=after)

    assert (None if first is None else first.decision_id) == since


# --- held at a standing (ADR 0015) ------------------------------------------------------------


def _held(number: int, channel: str, control_type: str, unheld_control_type: str) -> Version:
    """A version a standing held at ``channel`` / ``control_type``, whose own outcome had
    ``unheld_control_type``."""
    return Version(
        decision_id=f"d{number}",
        version=number,
        decided_at=T0 + timedelta(hours=number),
        channel=channel,
        control_type=control_type,
        policy=POLICY,
        unheld_control_type=unheld_control_type,
        held=True,
    )


@pytest.mark.parametrize(
    ("unheld_control_type", "expected"),
    [("none", False), ("documentary", True), ("physical", True)],
    ids=["own-outcome-no-control", "own-outcome-weaker-control", "own-outcome-same-control"],
)
def test_a_held_version_is_controlled_only_when_its_own_outcome_was(
    unheld_control_type: str, expected: bool
) -> None:
    assert controlled(_held(2, "red", "physical", unheld_control_type)) is expected


def test_after_a_report_a_version_held_at_the_control_reported_does_not_wait() -> None:
    versions = [
        _version(1, "red", "physical"),
        _held(2, "red", "physical", "none"),
        _held(3, "red", "physical", "documentary"),
    ]

    assert first_controlled(versions, after=1) == versions[2]
    assert first_controlled(versions[:2], after=1) is None
    assert first_controlled(versions) == versions[0]


def test_a_held_latest_version_is_the_one_an_inspection_follows() -> None:
    """It carries everything the lower versions were given, in its own policy's order."""
    versions = [_version(1, "red", "physical"), _held(2, "red", "physical", "none")]

    assert controlling(versions) == versions[1]


def test_without_a_standing_the_strictest_version_is_followed_as_before() -> None:
    """Versions decided before ADR 0015 were not held: an amendment may have lowered one."""
    versions = [_version(1, "red", "physical"), _version(2, "green", "none")]

    assert controlling(versions) == versions[0]


# --- where a declaration's inspection stands ----------------------------------------------------

WAITING_AGAIN = [("red", "physical"), ("green", "none"), ("orange", "scanner")]


@pytest.mark.parametrize(
    ("outcomes", "drafted", "reported", "expected", "since"),
    [
        ([("green", "none")], None, None, "none", None),
        ([("red", "physical")], None, None, "waiting", "d1"),
        ([("red", "physical")], "paused", None, "paused", None),
        ([("red", "physical")], None, 1, "signed", None),
        (WAITING_AGAIN, None, 1, "waiting", "d3"),
        (WAITING_AGAIN, None, 3, "signed", None),
        (WAITING_AGAIN, "open", 1, "open", None),
        ([("green", "none")], None, 1, "signed", None),
    ],
    ids=[
        "nothing-to-inspect",
        "waiting",
        "drafted",
        "reported",
        "waiting-again-after-a-report",
        "reported-again",
        "drafted-again",
        "inspected-without-a-control",
    ],
)
def test_a_declaration_waits_drafts_or_is_signed_as_the_waiting_list_says(
    outcomes: list[tuple[str, str]],
    drafted: str | None,
    reported: int | None,
    expected: str,
    since: str | None,
) -> None:
    versions = [_version(n, *outcome) for n, outcome in enumerate(outcomes, start=1)]

    status, waits = inspection_status(versions, drafted, reported)

    assert status == expected
    assert (None if waits is None else waits.decision_id) == since


def test_a_held_version_after_a_report_does_not_make_a_declaration_wait() -> None:
    versions = [_version(1, "red", "physical"), _held(2, "red", "physical", "none")]

    assert inspection_status(versions, None, 1) == ("signed", None)
