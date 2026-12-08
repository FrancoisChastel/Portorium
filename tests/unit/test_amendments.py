"""Declarations amended after a control channel are listed for analysts.

An amendment can move a declaration to a segment with a lower sampling rate, or out of the
conditions a rule tests, after the declarant has seen that it was sent to a control. Statistics
already keep a selected declaration in the control group; this list shows where it happened.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.index.amendments import AmendedAfterControl, amended_after_control
from tests.decision_variants import (
    BASE_POLICY,
    DECIDED_AT,
    FOOTWEAR,
    SEGMENTED_POLICY,
    index_decisions,
    store_policies,
    stored_decision,
)
from tests.factories import declaration, line, rule

ELECTRONICS = [line(hs_code="85171300")]
FLOOR = rule("R-FLOOR", FOOTWEAR, channel="orange", control_type="scanner", mandatory=True)


def _at(hours: int) -> datetime:
    return DECIDED_AT + timedelta(hours=hours)


def _decision(
    number: int,
    declaration_id: str,
    version: int,
    hours: int,
    *,
    policy: int = BASE_POLICY,
    electronics: bool = False,
) -> Decision:
    """Footwear meets the rule (orange) and, under the segmented policy, the draw (red);
    electronics meets neither (green)."""
    lines = {"line_items": ELECTRONICS} if electronics else {}
    return stored_decision(
        f"00000000-0000-0000-0003-{number:012d}",
        subject=declaration(declaration_id=declaration_id, version=version, **lines),
        rules=[FLOOR],
        policy_version=policy,
        decided_at=_at(hours),
    )


def _listed(session: Session, hours: int) -> list[tuple[str, int, str, int, str]]:
    return [
        (
            row.declaration_id,
            row.earlier_version,
            row.earlier_channel,
            row.later_version,
            row.later_channel,
        )
        for row in amended_after_control(session, _at(hours))
    ]


def test_amendment_after_a_control_channel_is_listed_with_both_versions(
    session: Session,
) -> None:
    store_policies(session)
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1, 0, policy=SEGMENTED_POLICY),
            _decision(2, "D-1", 2, 3, policy=SEGMENTED_POLICY, electronics=True),
        ],
    )

    (amended,) = amended_after_control(session, _at(4))

    assert amended == AmendedAfterControl(
        declaration_id="D-1",
        earlier_version=1,
        earlier_decided_at=_at(0),
        earlier_channel="red",
        earlier_segment="NBO:import:64",
        earlier_selected=True,
        later_version=2,
        later_decided_at=_at(3),
        later_channel="green",
        later_segment="NBO:import:85",
        later_selected=False,
    )


def test_only_versions_decided_by_as_of_are_considered(session: Session) -> None:
    store_policies(session)
    index_decisions(
        session, [_decision(1, "D-1", 1, 0), _decision(2, "D-1", 2, 5, electronics=True)]
    )

    assert _listed(session, 4) == []
    assert _listed(session, 5) == [("D-1", 1, "orange", 2, "green")]


def test_amendment_after_the_default_channel_or_none_at_all_is_not_listed(
    session: Session,
) -> None:
    store_policies(session)
    index_decisions(
        session,
        [
            _decision(1, "D-GREEN-FIRST", 1, 0, electronics=True),
            _decision(2, "D-GREEN-FIRST", 2, 1),
            _decision(3, "D-NEVER-AMENDED", 1, 0),
        ],
    )

    assert _listed(session, 9) == []


def test_first_controlled_version_is_compared_with_the_latest_version_after_it(
    session: Session,
) -> None:
    store_policies(session)
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1, 0, electronics=True),
            _decision(2, "D-1", 2, 1),
            _decision(3, "D-1", 3, 2),
            _decision(4, "D-1", 4, 3, electronics=True),
            _decision(5, "D-2", 1, 0),
            _decision(6, "D-2", 2, 1),
        ],
    )

    assert _listed(session, 9) == [
        ("D-1", 2, "orange", 4, "green"),
        ("D-2", 1, "orange", 2, "orange"),
    ]


def test_nothing_is_listed_without_decisions(session: Session) -> None:
    store_policies(session)

    assert amended_after_control(session, _at(0)) == []


def test_nothing_is_listed_before_any_policy_exists(session: Session) -> None:
    assert amended_after_control(session, _at(0)) == []
