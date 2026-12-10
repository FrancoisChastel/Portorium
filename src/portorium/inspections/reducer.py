"""The content of an inspection is the fold of its events.

``apply(state, event)`` returns the state after one event, or raises when the event cannot follow
that state: an inspection opened twice, a change to a signed inspection, a writer who does not own
it, a pause of an inspection that is not open, a reference to something the draft does not hold.
The service applies each new event before storing it, and folds the stored events to read an
inspection, so a chain that could not have been written does not fold.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any, cast

from portorium.errors import InspectionNotOpen, InvalidRequest, NotOwner
from portorium.inspections import drafting
from portorium.inspections.events import (
    Event,
    Opened,
    OpenedAsRevision,
    PendingEntered,
    Signed,
    TakenOver,
    TimeNoteAdded,
)
from portorium.inspections.state import (
    ChecklistTick,
    ClockEntry,
    ClockKind,
    InspectionState,
    Pending,
    ReasonCheck,
    Status,
)


def _opened(event: Event, payload: Opened) -> InspectionState:
    return InspectionState(
        inspection_id=event.inspection_id,
        **payload.model_dump(exclude={"kind", "reasons", "checklist", "proposals", "dropped"}),
        status="open",
        owner=event.actor,
        sequence=event.sequence,
        hash=event.hash,
        opened_at=event.at,
        updated_at=event.at,
        clock=[ClockEntry(kind="opened", at=event.at)],
        proposals=payload.proposals,
        dropped=payload.dropped,
        reason_checks=[ReasonCheck(reason=reason) for reason in payload.reasons],
        checklist=[ChecklistTick(item=item) for item in payload.checklist],
    )


def _opened_as_revision(event: Event, payload: OpenedAsRevision) -> InspectionState:
    """A revision starts open, owned by whoever opened it, with the draft it corrects."""
    seeded = payload.draft
    return InspectionState(
        inspection_id=event.inspection_id,
        **payload.model_dump(exclude={"kind", "draft"}),
        **{name: getattr(seeded, name) for name in type(seeded).model_fields},
        status="open",
        owner=event.actor,
        sequence=event.sequence,
        hash=event.hash,
        opened_at=event.at,
        updated_at=event.at,
        clock=[ClockEntry(kind="opened", at=event.at)],
    )


def _moved(
    state: InspectionState, at: datetime, kind: ClockKind, start: Status, end: Status
) -> InspectionState:
    if state.status != start:
        raise InspectionNotOpen(f"The inspection is {state.status}, not {start}.")
    clock = [*state.clock, ClockEntry(kind=kind, at=at)]
    return state.model_copy(update={"status": end, "clock": clock})


def _taken_over(state: InspectionState, event: Event) -> InspectionState:
    if event.actor == state.owner:
        raise InvalidRequest("You already own this inspection.")
    return state.model_copy(update={"owner": event.actor})


def _pending_entered(state: InspectionState, event: Event) -> InspectionState:
    moved = _moved(state, event.at, "pending_entered", "open", "pending_external")
    payload = cast(PendingEntered, event.payload)
    pending = Pending(**payload.model_dump(exclude={"kind"}), since=event.at)
    return moved.model_copy(update={"pending": pending})


def _pending_left(state: InspectionState, event: Event) -> InspectionState:
    moved = _moved(state, event.at, "pending_left", "pending_external", "open")
    return moved.model_copy(update={"pending": None})


def _signed(state: InspectionState, event: Event) -> InspectionState:
    """Only an open inspection is signed, and only by its owner (checked by ``apply``)."""
    moved = _moved(state, event.at, "signed", "open", "signed")
    payload = cast(Signed, event.payload)
    if payload.revision != state.revision:
        raise InvalidRequest(f"This draft is revision {state.revision}.")
    return moved.model_copy(update={"report_id": payload.report_id})


_Lifecycle = Callable[[InspectionState, Event], InspectionState]
_LIFECYCLE: dict[str, _Lifecycle] = {
    "taken_over": _taken_over,
    "paused": lambda state, event: _moved(state, event.at, "paused", "open", "paused"),
    "resumed": lambda state, event: _moved(state, event.at, "resumed", "paused", "open"),
    "pending_entered": _pending_entered,
    "pending_left": _pending_left,
    "signed": _signed,
}
"""Events that may be written whatever the inspection's status, until it is signed."""

_Drafting = Callable[[InspectionState, Any], InspectionState]
_DRAFTING: dict[str, _Drafting] = {
    "correction_recorded": drafting.correction_recorded,
    "correction_resolved": drafting.correction_resolved,
    "correction_removed": drafting.correction_removed,
    "proposal_confirmed": drafting.proposal_confirmed,
    "proposal_rejected": drafting.proposal_rejected,
    "proposal_reopened": drafting.proposal_reopened,
    "suggestion_recorded": drafting.suggestion_recorded,
    "findings_added": drafting.findings_added,
    "finding_updated": drafting.finding_updated,
    "finding_removed": drafting.finding_removed,
    "reason_checked": drafting.reason_checked,
    "checklist_ticked": drafting.checklist_ticked,
    "details_updated": drafting.details_updated,
    "outcome_declared": drafting.outcome_declared,
}
"""Events that write the draft, only while the inspection is open."""


def _draft(state: InspectionState, event: Event) -> InspectionState:
    if state.status != "open":
        raise InspectionNotOpen(f"The inspection is {state.status}; resume it to write to it.")
    payload = event.payload
    if isinstance(payload, TimeNoteAdded):
        return drafting.time_note_added(state, payload, event.at)
    return _DRAFTING[event.kind](state, payload)


def apply(state: InspectionState | None, event: Event) -> InspectionState:
    """The state after ``event``. Raises ``InvalidRequest``, ``InspectionNotOpen`` or
    ``NotOwner`` when the event cannot follow ``state``."""
    if isinstance(event.payload, Opened | OpenedAsRevision):
        if state is not None:
            raise InvalidRequest("The inspection is already open.")
        if isinstance(event.payload, Opened):
            return _opened(event, event.payload)
        return _opened_as_revision(event, event.payload)
    if state is None:
        raise InvalidRequest("An inspection starts with the event that opens it.")
    if state.status == "signed":
        raise InspectionNotOpen("The inspection is signed and can no longer change.")
    if not isinstance(event.payload, TakenOver) and event.actor != state.owner:
        raise NotOwner("Only the officer who owns the inspection can write to it.")
    lifecycle = _LIFECYCLE.get(event.kind)
    changed = lifecycle(state, event) if lifecycle else _draft(state, event)
    return changed.model_copy(
        update={"sequence": event.sequence, "hash": event.hash, "updated_at": event.at}
    )


def fold(events: Iterable[Event]) -> InspectionState:
    """The state after every event, in order. Raises like ``apply``, and ``InvalidRequest`` when
    there is no event."""
    state: InspectionState | None = None
    for event in events:
        state = apply(state, event)
    if state is None:
        raise InvalidRequest("An inspection starts with the event that opens it.")
    return state
