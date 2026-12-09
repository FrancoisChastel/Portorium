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
