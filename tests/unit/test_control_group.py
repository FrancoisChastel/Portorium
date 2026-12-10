"""The control group counts each declaration once, at its first selected version.

The draw is ``HMAC(seed, declaration_id)``, so every version of a declaration gets the same draw.
Whether a version is selected also depends on the rate of that version's segment under the policy
it was decided with, so versions of one declaration can differ in selection. A declaration that
was selected at any version stays in the control group, at the version it was drawn at.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Select, String, cast, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.index.control_group import ControlGroupMember, control_group
from portorium.index.orm import DecisionFact
from portorium.reports.latest import inspected_versions
from tests.decision_variants import (
    BASE_POLICY,
    DECIDED_AT,
    RANDOM_POLICY,
    SEGMENTED_POLICY,
    index_decisions,
    stored_decision,
)
from tests.factories import declaration, line
from tests.inspections_support import decide, in_force, opened, uncontrolled
from tests.reports_support import ready, revise, signed, write
from tests.support import data

ELECTRONICS = [line(hs_code="85171300")]
"""Chapter 85: rate 0 under the segmented policy, where chapter 64 has rate 1."""


def _at(hours: int) -> datetime:
    return DECIDED_AT + timedelta(hours=hours)


def _decision(
    number: int,
    declaration_id: str,
    version: int,
    policy: int = SEGMENTED_POLICY,
    hours: int = 0,
    electronics: bool = False,
) -> Decision:
    lines = {"line_items": ELECTRONICS} if electronics else {}
    return stored_decision(
        f"00000000-0000-0000-0001-{number:012d}",
        subject=declaration(declaration_id=declaration_id, version=version, **lines),
        policy_version=policy,
        decided_at=_at(hours),
    )


def _units(members: list[ControlGroupMember]) -> list[tuple[str, int]]:
    return [(member.declaration_id, member.declaration_version) for member in members]


def test_every_version_of_a_declaration_gets_the_same_draw_but_its_own_rate() -> None:
    footwear = _decision(1, "D-AMENDED", 1)
    electronics = _decision(2, "D-AMENDED", 2, electronics=True)
    footwear_again = _decision(3, "D-AMENDED", 3)

    draws = [d.result["random"] for d in (footwear, electronics, footwear_again)]

    assert len({draw["draw"] for draw in draws}) == 1
    assert [(draw["segment"], draw["rate"], draw["selected"]) for draw in draws] == [
        ("NBO:import:64", 1.0, True),
        ("NBO:import:85", 0.0, False),
        ("NBO:import:64", 1.0, True),
    ]


def test_amendment_into_a_lower_rate_segment_leaves_the_declaration_in_the_group_at_v1(
    session: Session,
) -> None:
    index_decisions(
        session, [_decision(1, "D-1", 1), _decision(2, "D-1", 2, hours=3, electronics=True)]
    )

    members = control_group(session, _at(4), inspected_versions)

    assert _units(members) == [("D-1", 1)]
    assert (members[0].segment, members[0].rate) == ("NBO:import:64", 1.0)
    assert members[0].decision_id == "00000000-0000-0000-0001-000000000001"


def test_declaration_never_selected_is_not_in_the_group(session: Session) -> None:
    index_decisions(
        session,
        [
            _decision(1, "D-GREEN", 1, policy=BASE_POLICY),
            _decision(2, "D-GREEN", 2, policy=BASE_POLICY, hours=1),
            _decision(3, "D-CHAPTER-85", 1, electronics=True),
        ],
    )

    assert control_group(session, _at(4), inspected_versions) == []


def test_declaration_selected_only_at_v2_is_in_the_group_at_v2_once_decided(
    session: Session,
) -> None:
    index_decisions(
        session, [_decision(1, "D-1", 1, electronics=True), _decision(2, "D-1", 2, hours=3)]
    )

    before = control_group(session, _at(1), inspected_versions)
    after = control_group(session, _at(3), inspected_versions)

    assert before == []
    assert _units(after) == [("D-1", 2)]
    assert after[0].segment == "NBO:import:64"


def test_declaration_selected_at_every_version_counts_once_at_its_first(session: Session) -> None:
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1, policy=RANDOM_POLICY),
            _decision(2, "D-1", 2, policy=RANDOM_POLICY, hours=1),
            _decision(3, "D-1", 3, policy=RANDOM_POLICY, hours=2),
            _decision(4, "D-2", 1, policy=RANDOM_POLICY, hours=5),
        ],
    )

    early = control_group(session, _at(4), inspected_versions)
    later = control_group(session, _at(5), inspected_versions)

    assert _units(early) == [("D-1", 1)]
    assert _units(later) == [("D-1", 1), ("D-2", 1)]
    assert (later[0].policy_version, later[0].rate) == (RANDOM_POLICY, 1.0)


def test_member_without_an_inspection_is_non_response(session: Session) -> None:
    index_decisions(session, [_decision(1, "D-1", 1)])

    (member,) = control_group(session, _at(1), inspected_versions)

    assert member.inspected_version is None


def _every_version(as_of: datetime) -> Select[str, int, str]:
    """A seam that breaks its contract: every decided version, as if all were inspected."""
    return select(
        DecisionFact.declaration_id,
        DecisionFact.declaration_version,
        cast(DecisionFact.declaration_version, String).label("result"),
    ).where(DecisionFact.decided_at <= as_of)


def test_inspected_version_is_reported_once_even_when_the_seam_gives_two(
    session: Session,
) -> None:
    index_decisions(
        session,
        [
            _decision(1, "D-1", 1),
            _decision(2, "D-1", 2, hours=3, electronics=True),
            _decision(3, "D-NOT-SELECTED", 1, electronics=True),
        ],
    )

    members = control_group(session, _at(4), inspected=_every_version)

    assert [
        (m.declaration_id, m.declaration_version, m.inspected_version, m.result) for m in members
    ] == [("D-1", 1, 2, "2")]


def test_no_decision_means_an_empty_group(session: Session) -> None:
    assert control_group(session, _at(0), inspected_versions) == []


# --- the seam, fed by signed reports ---------------------------------------------------------

SELECTED_CHAPTER = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow", "hs_chapter"],
    "rates": {"NBO:import:85": 1.0},
    "channel": "orange",
    "control_type": "documentary",
}
"""Chapter 85 is always drawn; nothing else is."""


@pytest.fixture
def drawn(client: TestClient) -> dict[str, dict[str, Any]]:
    """A declaration drawn into the control group and inspected, one drawn and never inspected,
    and one neither drawn nor controlled that an officer chose to inspect anyway."""
    in_force(client, random=SELECTED_CHAPTER)
    member = decide(client, declaration_id="D-MEMBER", line_items=[line(1, hs_code="85171300")])
    decide(client, declaration_id="D-NOT-INSPECTED", line_items=[line(1, hs_code="85171300")])
    chosen = uncontrolled(client, "D-CHOSEN")
    reports = {
        "member": signed(client, ready(client, opened(client, member["id"]))),
        "chosen": signed(client, ready(client, opened(client, chosen["id"]))),
    }
    assert reports["chosen"]["report"]["header"]["control_instructed"] == "none"
    return reports


Outcome = tuple[str, int | None, str | None]


def _inspected(db: Session, as_of: datetime) -> list[Outcome]:
    members = control_group(db, as_of, inspected_versions)
    return [(m.declaration_id, m.inspected_version, m.result) for m in members]


def _at_signing(report: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(report["signed_at"])


def test_a_member_s_outcome_is_its_signed_report_and_a_chosen_declaration_adds_no_member(
    drawn: dict[str, dict[str, Any]], db: Session
) -> None:
    signed_at = _at_signing(drawn["chosen"])

    members = _inspected(db, signed_at)
    inspected = db.execute(inspected_versions(signed_at)).all()

    assert members == [("D-MEMBER", 1, "compliant"), ("D-NOT-INSPECTED", None, None)]
    assert sorted(tuple(row) for row in inspected) == [
        ("D-CHOSEN", 1, "compliant"),
        ("D-MEMBER", 1, "compliant"),
    ]


def test_before_its_report_is_signed_a_member_is_non_response(
    drawn: dict[str, dict[str, Any]], db: Session
) -> None:
    before = _at_signing(drawn["member"]) - timedelta(microseconds=1)

    assert _inspected(db, before) == [("D-MEMBER", None, None), ("D-NOT-INSPECTED", None, None)]


FINDING = {"type": "VAL.001", "line_no": 1, "fields": {"declared_value": "1", "found_value": "2"}}


def test_a_revised_report_gives_its_own_result_once_per_declaration(
    client: TestClient, drawn: dict[str, dict[str, Any]], db: Session
) -> None:
    draft = data(revise(client, drawn["member"]))
    revised = signed(
        client, write(client, draft, {"kind": "findings_added", "findings": [FINDING]})
    )

    at_first = db.execute(inspected_versions(_at_signing(drawn["member"]))).all()
    at_later = db.execute(inspected_versions(_at_signing(revised))).all()

    assert [tuple(row) for row in at_first] == [("D-MEMBER", 1, "compliant")]
    assert sorted(tuple(row) for row in at_later) == [
        ("D-CHOSEN", 1, "compliant"),
        ("D-MEMBER", 1, "irregularity"),
    ]
    assert _inspected(db, _at_signing(revised))[0] == ("D-MEMBER", 1, "irregularity")


def test_a_member_whose_latest_report_is_not_performed_is_non_response(
    client: TestClient, drawn: dict[str, dict[str, Any]], db: Session
) -> None:
    draft = data(revise(client, drawn["member"]))
    for check in draft["draft"]["reason_checks"]:
        unchecked = {"kind": "reason_checked", "reason": check["reason"], "answer": "not_checked"}
        draft = write(client, draft, unchecked)
    draft = write(client, draft, {"kind": "details_updated", "control_performed": "none"})
    outcome = {"result": "not_performed", "reason": "goods_unavailable", "note": "Left."}
    revised = signed(client, write(client, draft, {"kind": "outcome_declared", "outcome": outcome}))

    assert revised["result"] == "not_performed"
    assert _inspected(db, _at_signing(revised))[0] == ("D-MEMBER", None, None)


def test_a_member_inspected_before_its_first_selected_version_is_non_response_until_that_version_is(
    client: TestClient, db: Session
) -> None:
    """Version 1 was neither drawn nor controlled, and an officer inspected it anyway; version 2
    was drawn. The report on version 1 says nothing about the version drawn, until version 2 is
    inspected, as the next revision."""
    in_force(client, random=SELECTED_CHAPTER)
    first = signed(client, ready(client, opened(client, uncontrolled(client, "D-LATE")["id"])))
    drawn_version = decide(
        client, declaration_id="D-LATE", version=2, line_items=[line(1, hs_code="85171300")]
    )

    before = _inspected(db, _at_signing(first) + timedelta(hours=1))
    second = signed(client, ready(client, opened(client, drawn_version["id"])))

    assert before == [("D-LATE", None, None)]
    assert (second["revision"], second["declaration_version"]) == (2, 2)
    assert _inspected(db, _at_signing(second)) == [("D-LATE", 2, "compliant")]
