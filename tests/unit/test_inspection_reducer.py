"""The content of an inspection is the fold of its events, and an event that cannot follow is
refused."""

from __future__ import annotations

from datetime import date

import pytest

from portorium.errors import (
    ApiError,
    CorrectionExists,
    InspectionNotOpen,
    InvalidRequest,
    NotOwner,
)
from portorium.inspections.events import (
    ChecklistTicked,
    Paused,
    Payload,
    PendingEntered,
    PendingLeft,
    ReasonChecked,
    Resumed,
    TakenOver,
    TimeNoteAdded,
)
from portorium.inspections.reducer import apply, fold
from portorium.inspections.state import Proposal
from tests.inspection_drafts import (
    OFFICER,
    OTHER_OFFICER,
    RULE_REASON,
    SIGNAL_REASON,
    T0,
    Draft,
    opened,
    write,
)

PENDING = PendingEntered(reason="laboratory_analysis", expected_on=date(2026, 6, 30))

LIFECYCLE: list[tuple[str, list[Payload], str | None, type[ApiError] | None]] = [
    ("pause", [Paused()], "paused", None),
    ("pause-resume", [Paused(), Resumed()], "open", None),
    ("pending", [PENDING], "pending_external", None),
    ("pending-back", [PENDING, PendingLeft()], "open", None),
    ("resume-open", [Resumed()], None, InspectionNotOpen),
    ("pause-twice", [Paused(), Paused()], None, InspectionNotOpen),
    ("leave-pending-open", [PendingLeft()], None, InspectionNotOpen),
    ("pending-while-paused", [Paused(), PENDING], None, InspectionNotOpen),
    ("resume-pending", [PENDING, Resumed()], None, InspectionNotOpen),
]


@pytest.mark.parametrize(
    ("payloads", "status", "refused"),
    [case[1:] for case in LIFECYCLE],
    ids=[case[0] for case in LIFECYCLE],
)
def test_status_moves_only_along_its_transitions(
    payloads: list[Payload], status: str | None, refused: type[ApiError] | None
) -> None:
    draft = Draft.opened()
    *before, last = payloads
    for payload in before:
        draft.add(payload)

    if refused is not None:
        with pytest.raises(refused):
            draft.add(last)
        return
    draft.add(last)
    assert draft.state.status == status


def test_an_opened_inspection_is_owned_by_who_opened_it_and_answers_nothing() -> None:
    state = Draft.opened().state

    assert (state.status, state.owner, state.sequence) == ("open", OFFICER, 1)
    assert [(check.reason, check.answer) for check in state.reason_checks] == [
        (RULE_REASON, None),
        (SIGNAL_REASON, None),
    ]
    assert [(tick.item, tick.ticked) for tick in state.checklist] == [
        ("packages", False),
        ("seals", False),
    ]
    assert state.clock[0].at == T0


def test_pending_external_records_its_reason_and_expected_date() -> None:
    state = Draft.opened().add(PENDING, minutes=5).state

    assert state.pending is not None
    assert (state.pending.reason, state.pending.expected_on) == (
        "laboratory_analysis",
        date(2026, 6, 30),
    )
    assert Draft.opened().add(PENDING).add(PendingLeft()).state.pending is None


@pytest.mark.parametrize(
    "payload",
    [
        TimeNoteAdded(note="Waited for the forklift."),
        ReasonChecked(reason=RULE_REASON, answer=None),
    ],
    ids=["time-note", "reason-check"],
)
def test_only_the_owner_writes(payload: Payload) -> None:
    with pytest.raises(NotOwner):
        Draft.opened().add(payload, actor=OTHER_OFFICER)


@pytest.mark.parametrize("payload", [Paused(), PENDING], ids=["pause", "pending"])
def test_only_the_owner_moves_the_inspection(payload: Payload) -> None:
    with pytest.raises(NotOwner):
        Draft.opened().add(payload, actor=OTHER_OFFICER)


def test_taking_over_makes_the_writer_the_owner_and_locks_out_the_previous_one() -> None:
    draft = Draft.opened().add(Paused()).add(TakenOver(reason="Flo is off sick."), OTHER_OFFICER)

    assert (draft.state.owner, draft.state.status) == (OTHER_OFFICER, "paused")
    with pytest.raises(NotOwner):
        draft.add(Resumed(), actor=OFFICER)
    draft.add(Resumed(), actor=OTHER_OFFICER)


def test_the_owner_cannot_take_over_their_own_inspection() -> None:
    with pytest.raises(InvalidRequest, match="already own"):
        Draft.opened().add(TakenOver(reason="mine"))


@pytest.mark.parametrize(
    "payload",
    [
        TimeNoteAdded(note="note"),
        ReasonChecked(reason=RULE_REASON, answer="confirmed"),
        ChecklistTicked(item="seals", ticked=True),
    ],
    ids=["time-note", "reason", "checklist"],
)
def test_a_paused_or_pending_draft_cannot_be_written(payload: Payload) -> None:
    for move in (Paused(), PENDING):
        with pytest.raises(InspectionNotOpen):
            Draft.opened().add(move).add(payload)


def test_a_signed_inspection_takes_no_event() -> None:
    draft = Draft.opened()
    signed = draft.state.model_copy(update={"status": "signed"})
    event = Draft.opened().add(Paused()).events[1]

    with pytest.raises(InspectionNotOpen, match="signed"):
        apply(signed, event)


def test_an_inspection_starts_with_its_opening_and_opens_once() -> None:
    later = Draft.opened().add(Paused()).events[1]

    with pytest.raises(InvalidRequest):
        apply(None, later)
    with pytest.raises(InvalidRequest, match="already open"):
        Draft.opened().add(opened())
    with pytest.raises(InvalidRequest):
        fold([])


def test_reason_checks_and_checklist_ticks_are_stored_and_can_be_undone() -> None:
    draft = Draft.opened()
    draft.add(ReasonChecked(reason=SIGNAL_REASON, answer="not_confirmed"))
    draft.add(ChecklistTicked(item="seals", ticked=True))
    draft.add(ReasonChecked(reason=SIGNAL_REASON, answer=None))

    state = draft.state
    assert [check.answer for check in state.reason_checks] == [None, None]
    assert [tick.ticked for tick in state.checklist] == [False, True]
    with pytest.raises(InvalidRequest, match="no reason"):
        draft.add(ReasonChecked(reason="rule:R-9@1", answer="confirmed"))
    with pytest.raises(InvalidRequest, match="no item"):
        draft.add(ChecklistTicked(item="pallets", ticked=True))


def test_every_event_moves_the_head() -> None:
    draft = Draft.opened().add(TimeNoteAdded(note="Started late."), minutes=3)

    state = draft.state
    assert (state.sequence, state.hash) == (2, draft.events[-1].hash)
    assert state.updated_at > state.opened_at
    assert state.time_notes[0].note == "Started late."


# --- findings, corrections and proposals ------------------------------------------------

PROPOSAL = Proposal(
    id="P1",
    plugin_id="value-outlier",
    plugin_version="0.2.0",
    model_version="vo-3",
    type="VAL.001",
    line_no=1,
    prefill={"found_value": "15000"},
    confidence=0.7,
)


def test_removing_a_finding_made_from_a_correction_leaves_the_correction_unresolved() -> None:
    draft = Draft.opened()
    write(
        draft,
        {
            "kind": "correction_recorded",
            "path": "line.customs_value",
            "line_no": 1,
            "found": "15000",
        },
    )
    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "confirmed",
            "type": "VAL.001",
        },
    )
    assert draft.state.corrections[0].resolution is not None

    write(draft, {"kind": "finding_removed", "finding_id": "F1"})

    state = draft.state
    assert (state.findings, state.corrections[0].resolution) == ([], None)
    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "confirmed",
            "type": "VAL.001",
        },
    )
    assert [finding.id for finding in draft.state.findings] == ["F2"]


def test_removing_a_correction_removes_the_finding_it_made() -> None:
    draft = Draft.opened()
    write(
        draft,
        {
            "kind": "correction_recorded",
            "path": "line.customs_value",
            "line_no": 1,
            "found": "15000",
        },
    )
    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "confirmed",
            "type": "VAL.001",
        },
    )
    write(draft, {"kind": "findings_added", "findings": [{"type": "QTY.003"}]})

    write(draft, {"kind": "correction_removed", "correction_id": "C1"})

    state = draft.state
    assert (state.corrections, [finding.id for finding in state.findings]) == ([], ["F2"])
    with pytest.raises(InvalidRequest, match="no correction C1"):
        write(draft, {"kind": "correction_removed", "correction_id": "C1"})


def test_a_correction_is_resolved_once() -> None:
    draft = Draft.opened()
    write(
        draft,
        {
            "kind": "correction_recorded",
            "path": "line.customs_value",
            "line_no": 1,
            "found": "15000",
        },
    )
    write(
        draft,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "administrative",
            "justification": "Typing error by the broker.",
        },
    )

    with pytest.raises(InvalidRequest, match="already resolved"):
        write(
            draft,
            {
                "kind": "correction_resolved",
                "correction_id": "C1",
                "resolution": "confirmed",
                "type": "VAL.001",
            },
        )


SAME_PLACE = [
    ("value", {"path": "line.customs_value", "line_no": 1, "found": "15000"}, {"found": "16000"}),
    ("declaration", {"path": "declaration.regime_code", "found": "IM7"}, {"found": "IM5"}),
    ("added-line", {"path": "line.added", "line_no": 3}, {}),
    (
        "removed-line",
        {"path": "line.removed", "line_no": 2, "justification": "Not on the truck."},
        {},
    ),
]


@pytest.mark.parametrize(
    ("first", "second"), [case[1:] for case in SAME_PLACE], ids=[case[0] for case in SAME_PLACE]
)
def test_one_live_correction_per_path_and_line(
    first: dict[str, object], second: dict[str, object]
) -> None:
    draft = write(Draft.opened(), {"kind": "correction_recorded"} | first)

    with pytest.raises(CorrectionExists, match="remove it") as refused:
        write(draft, {"kind": "correction_recorded"} | first | second)

    assert (refused.value.status_code, refused.value.code) == (409, "correction_exists")
    assert refused.value.details == {"correction_id": "C1"}
    write(draft, {"kind": "correction_removed", "correction_id": "C1"})
    write(draft, {"kind": "correction_recorded"} | first | second)
    assert [item.id for item in draft.state.corrections] == ["C2"]


def test_the_same_path_on_another_line_is_another_correction() -> None:
    draft = Draft.opened()
    for line_no in (1, 2):
        write(
            draft,
            {
                "kind": "correction_recorded",
                "path": "line.hs_code",
                "line_no": line_no,
                "found": "640419",
            },
        )

    assert [item.line_no for item in draft.state.corrections] == [1, 2]


def test_a_confirmed_proposal_becomes_a_finding_and_its_removal_undecides_it() -> None:
    draft = Draft.opened(proposals=[PROPOSAL])
    write(
        draft,
        {"kind": "proposal_confirmed", "proposal_id": "P1", "fields": {"declared_value": "10000"}},
    )

    state = draft.state
    (finding,) = state.findings
    assert (state.proposals[0].status, state.proposals[0].finding_id) == ("confirmed", "F1")
    assert (finding.decision, finding.locked, finding.provenance.source) == (
        "confirmed",
        ["line_no", "found_value"],
        "automatic",
    )
    with pytest.raises(InvalidRequest, match="already confirmed"):
        write(draft, {"kind": "proposal_rejected", "proposal_id": "P1", "reason": "No."})

    write(draft, {"kind": "finding_removed", "finding_id": "F1"})
    assert (draft.state.proposals[0].status, draft.state.proposals[0].finding_id) == (
        "proposed",
        None,
    )


def test_a_rejected_proposal_keeps_its_reason_until_it_is_reopened() -> None:
    draft = Draft.opened(proposals=[PROPOSAL])
    write(draft, {"kind": "proposal_rejected", "proposal_id": "P1", "reason": "Invoice checked."})

    proposal = draft.state.proposals[0]
    assert (proposal.status, proposal.rejection) == ("rejected", "Invoice checked.")
    with pytest.raises(InvalidRequest, match="already rejected"):
        write(draft, {"kind": "proposal_confirmed", "proposal_id": "P1"})

    write(draft, {"kind": "proposal_reopened", "proposal_id": "P1"})

    reopened = draft.state.proposals[0]
    assert (reopened.status, reopened.rejection) == ("proposed", None)
    write(draft, {"kind": "proposal_confirmed", "proposal_id": "P1"})
    assert draft.state.proposals[0].status == "confirmed"


@pytest.mark.parametrize("decided", ["proposed", "confirmed"])
def test_only_a_rejected_proposal_is_reopened(decided: str) -> None:
    draft = Draft.opened(proposals=[PROPOSAL])
    if decided == "confirmed":
        write(draft, {"kind": "proposal_confirmed", "proposal_id": "P1"})

    with pytest.raises(InvalidRequest, match="only a rejected"):
        write(draft, {"kind": "proposal_reopened", "proposal_id": "P1"})


def test_details_change_only_where_given() -> None:
    draft = Draft.opened()
    write(draft, {"kind": "details_updated", "control_performed": "physical", "scope": "full"})
    write(draft, {"kind": "details_updated", "observations": "Pallets intact.", "scope": None})

    details = draft.state.details
    assert (details.control_performed, details.scope, details.observations) == (
        "physical",
        None,
        "Pallets intact.",
    )
