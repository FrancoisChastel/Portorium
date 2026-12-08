"""The control group counts each declaration once, at one decided version.

The draw is ``HMAC(seed, declaration_id)``, so every version of a declaration gets the same draw.
Whether a version is selected also depends on the rate of that version's segment under the policy
it was decided with, so versions of one declaration can differ in selection.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.index.control_group import ControlGroupMember, control_group
from portorium.index.orm import DecisionFact
from tests.decision_variants import (
    BASE_POLICY,
    DECIDED_AT,
    RANDOM_POLICY,
    SEGMENTED_POLICY,
    index_decisions,
    stored_decision,
)
from tests.factories import declaration, line

ELECTRONICS = [line(hs_code="85171300")]


def _at(hours: int) -> datetime:
    return DECIDED_AT + timedelta(hours=hours)


def _decision(number: int, declaration_id: str, version: int, policy: int, hours: int) -> Decision:
    return stored_decision(
        f"00000000-0000-0000-0001-{number:012d}",
        subject=declaration(declaration_id=declaration_id, version=version),
        policy_version=policy,
        decided_at=_at(hours),
    )


def _units(members: list[ControlGroupMember]) -> list[tuple[str, int]]:
    return [(member.declaration_id, member.declaration_version) for member in members]


def test_every_version_of_a_declaration_gets_the_same_draw_but_its_own_rate() -> None:
    footwear = stored_decision(
        "v1",
        subject=declaration(declaration_id="D-AMENDED"),
        policy_version=SEGMENTED_POLICY,
    )
    electronics = stored_decision(
        "v2",
        subject=declaration(declaration_id="D-AMENDED", version=2, line_items=ELECTRONICS),
        policy_version=SEGMENTED_POLICY,
    )
    same_segment = stored_decision(
        "v3",
        subject=declaration(declaration_id="D-AMENDED", version=3),
        policy_version=SEGMENTED_POLICY,
    )

    draws = [d.result["random"] for d in (footwear, electronics, same_segment)]

    assert len({draw["draw"] for draw in draws}) == 1
    assert [(draw["segment"], draw["rate"], draw["selected"]) for draw in draws] == [
        ("NBO:import:64", 1.0, True),
        ("NBO:import:85", 0.0, False),
        ("NBO:import:64", 1.0, True),
    ]


def test_declaration_selected_at_every_version_counts_once_at_its_latest(session: Session) -> None:
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1, RANDOM_POLICY, hours=0),
            _decision(2, "D-1", 2, RANDOM_POLICY, hours=1),
            _decision(3, "D-1", 3, RANDOM_POLICY, hours=2),
            _decision(4, "D-2", 1, RANDOM_POLICY, hours=0),
        ],
    )

    members = control_group(session, _at(5))

    assert _units(members) == [("D-1", 3), ("D-2", 1)]
    assert members[0].decision_id == "00000000-0000-0000-0001-000000000003"
    assert (members[0].segment, members[0].rate, members[0].policy_version) == (
        "NBO:import",
        1.0,
        RANDOM_POLICY,
    )


def test_as_of_picks_the_latest_version_decided_by_then(session: Session) -> None:
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1, RANDOM_POLICY, hours=0),
            _decision(2, "D-1", 2, RANDOM_POLICY, hours=10),
            _decision(3, "D-LATE", 1, RANDOM_POLICY, hours=10),
        ],
    )

    before = control_group(session, _at(1))
    exactly = control_group(session, _at(10))

    assert _units(before) == [("D-1", 1)]
    assert _units(exactly) == [("D-1", 2), ("D-LATE", 1)]


def test_declaration_whose_unit_version_was_not_selected_is_not_in_the_group(
    session: Session,
) -> None:
    amended = stored_decision(
        "00000000-0000-0000-0001-000000000002",
        subject=declaration(declaration_id="D-1", version=2, line_items=ELECTRONICS),
        policy_version=SEGMENTED_POLICY,
        decided_at=_at(3),
    )
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1, SEGMENTED_POLICY, hours=0),
            amended,
            _decision(3, "D-GREEN", 1, BASE_POLICY, hours=0),
        ],
    )

    while_footwear = control_group(session, _at(1))
    after_amendment = control_group(session, _at(4))

    assert _units(while_footwear) == [("D-1", 1)]
    assert after_amendment == []


def _first_versions(as_of: datetime) -> Select[str, int]:
    """Stands in for P2: every declaration was inspected at version 1."""
    return select(DecisionFact.declaration_id, DecisionFact.declaration_version).where(
        DecisionFact.declaration_version == 1, DecisionFact.decided_at <= as_of
    )


def test_inspected_version_is_the_unit_when_there_is_one(session: Session) -> None:
    amended = stored_decision(
        "00000000-0000-0000-0001-000000000002",
        subject=declaration(declaration_id="D-1", version=2, line_items=ELECTRONICS),
        policy_version=SEGMENTED_POLICY,
        decided_at=_at(3),
    )
    index_decisions(session, [_decision(1, "D-1", 1, SEGMENTED_POLICY, hours=0), amended])

    members = control_group(session, _at(4), inspected=_first_versions)

    assert _units(members) == [("D-1", 1)]
    assert members[0].segment == "NBO:import:64"


def test_no_decision_means_an_empty_group(session: Session) -> None:
    assert control_group(session, _at(0)) == []
