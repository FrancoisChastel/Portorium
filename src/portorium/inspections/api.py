"""Inspections over HTTP.

Writes need ``outcomes:record``, which only officers hold and no delegated token carries; reads
need ``outcomes:read``. Every write names the ``expected_sequence`` the client last saw and answers
with the inspection as it now is. See ``docs/inspections.md``.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from portorium.auth.dependencies import require
from portorium.auth.keys import SERVICE_SUBJECT
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal, scoped_office
from portorium.context import ContextDep
from portorium.db import SessionDep, utcnow
from portorium.decisions.orm import Decision
from portorium.declarations.models import Identifier
from portorium.envelope import Envelope, page_meta
from portorium.errors import InvalidRequest
from portorium.inspections import lists, service, starting, suggesting
from portorium.inspections.chain import chain_status
from portorium.inspections.checks import problems
from portorium.inspections.clock import active_time
from portorium.inspections.commands import Command, decide
from portorium.inspections.events import Paused, PendingEntered, PendingLeft, Resumed
from portorium.inspections.instructing import followed
from portorium.inspections.orm import Inspection
from portorium.inspections.state import (
    InspectionState,
    Opening,
    OpeningReason,
    PendingReason,
    Suggestion,
)
from portorium.inspections.values import Locale, Note, SuggestionText
from portorium.inspections.views import (
    EventOut,
    InspectionOut,
    InspectionSummary,
    WorkItem,
    draft_of,
    work_item,
)
from portorium.plugins.client import SERVICE_TOKEN_TTL_SECONDS
from portorium.schemas import MAX_INT32

router = APIRouter(tags=["inspections"])

Recorder = Annotated[Principal, Depends(require(Permission.OUTCOMES_RECORD))]
Reader = Annotated[Principal, Depends(require(Permission.OUTCOMES_READ))]
InspectionId = Annotated[str, Path(min_length=1, max_length=36)]
DecisionId = Annotated[str, Path(min_length=1, max_length=36)]
Office = Annotated[Identifier | None, Query()]
SequenceSeen = Annotated[int, Field(ge=0, le=MAX_INT32)]


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    expected_sequence: SequenceSeen
    """The ``sequence`` of the inspection as the client last read it."""


class Seen(_Body):
    pass


class EventIn(_Body):
    event: Command


class TakeOverIn(_Body):
    reason: Note


class SuggestIn(_Body):
    text: SuggestionText
    """What the officer found, in their own words: 1 to 1,000 characters."""
    locale: Locale


class SuggestionOut(BaseModel):
    sequence: int
    """The inspection's new last event, the suggestion: what the next write must say it saw."""
    suggestion: Suggestion


class OpenIn(BaseModel):
    """Why the officer opens this declaration rather than the next one waiting (ADR 0013)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    reason: OpeningReason
    note: Note | None = None

    @model_validator(mode="after")
    def _other_says_what(self) -> Self:
        if self.reason == "other" and self.note is None:
            raise ValueError("an 'other' reason needs a note")
        return self


class PendingIn(_Body):
    reason: PendingReason
    note: Note | None = None
    expected_on: date

    @model_validator(mode="after")
    def _other_says_what(self) -> Self:
        if self.reason == "other" and self.note is None:
            raise ValueError("an 'other' reason needs a note")
        return self


def _hidden(principal: Principal, subject: str) -> str | None:
    """Subjects are withheld from tokens delegated to an assistant."""
    return None if principal.delegated_plugin is not None else subject


def inspection_out(session: Session, loaded: service.Loaded, principal: Principal) -> InspectionOut:
    row, state, context = loaded.row, loaded.state, loaded.context
    newest = lists.newest_version(session, row.declaration_id)
    found = problems(state, context.snapshot, context.taxonomy, context.settings, newest)
    return InspectionOut(
        **{name: getattr(row, name) for name in _ROW_FIELDS},
        status=state.status,
        owner=_hidden(principal, state.owner),
        sequence=state.sequence,
        hash=state.hash,
        revision=state.revision,
        revises=state.revises,
        report_id=state.report_id,
        active_seconds=int(active_time(state.clock, row.closed_at or utcnow()).total_seconds()),
        opening=state.opening,
        decision=followed(session, loaded.controlling, row.declaration_id, row.declaration_version),
        draft=draft_of(state),
        problems=found,
        blockers=[problem for problem in found if problem.blocking],
    )


_ROW_FIELDS = (
    "id",
    "decision_id",
    "controlling_decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "opened_at",
    "updated_at",
    "closed_at",
    "taxonomy_version",
    "settings_version",
    "policy_version",
)


def _summary(inspection: Inspection, principal: Principal) -> InspectionSummary:
    return InspectionSummary(
        id=inspection.id,
        status=inspection.status,
        owner=_hidden(principal, inspection.owner),
        opened_at=inspection.opened_at,
        updated_at=inspection.updated_at,
        sequence=inspection.last_sequence,
    )


def _waiting_items(session: Session, firsts: list[Decision]) -> list[WorkItem]:
    known = lists.policies(session)
    rows = lists.decisions_of(session, [first.declaration_id for first in firsts])
    return [
        work_item(
            rows[first.declaration_id],
            versions=lists.versions(rows[first.declaration_id], known),
            waiting_since=first.decided_at,
        )
        for first in firsts
    ]


def _inspection_items(
    session: Session, inspections: list[Inspection], principal: Principal
) -> list[WorkItem]:
    known = lists.policies(session)
    rows = lists.decisions_of(session, [inspection.declaration_id for inspection in inspections])
    return [
        work_item(
            rows[inspection.declaration_id],
            inspection.decision_id,
            inspection.controlling_decision_id,
            _summary(inspection, principal),
            versions=lists.versions(rows[inspection.declaration_id], known),
        )
        for inspection in inspections
    ]


@router.post("/v1/decisions/{decision_id}/inspection", status_code=201)
def open_inspection(
    decision_id: DecisionId, body: OpenIn, principal: Recorder, session: SessionDep
) -> Envelope[InspectionOut]:
    """Open an inspection of the declaration this decision is about, on its latest version,
    rather than the next one waiting. It needs a reason, which the audit log records."""
    opening = Opening(via="direct", reason=body.reason, note=body.note)
    loaded = starting.open_inspection(session, decision_id, principal, opening)
    return Envelope(data=inspection_out(session, loaded, principal))


@router.post("/v1/inspections/next", status_code=201)
def start_next(
    principal: Recorder, session: SessionDep, office: Office = None
) -> Envelope[InspectionOut]:
    """Open an inspection of the oldest declaration waiting at the caller's office."""
    loaded = starting.start_next(session, principal, scoped_office(principal, office))
    return Envelope(data=inspection_out(session, loaded, principal))


@router.get("/v1/inspections")
def list_inspections(
    principal: Reader,
    session: SessionDep,
    status: Annotated[lists.ListStatus, Query()] = "waiting",
    office: Office = None,
    mine: Annotated[bool, Query(description="Only the caller's own inspections.")] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[WorkItem]]:
    """``waiting``: declarations to inspect, oldest first, without reasons. Otherwise the
    inspections in that status, oldest opened first; with ``mine``, only those the caller owns.
    Nothing waiting has an owner, so ``mine`` with ``waiting`` is refused."""
    office = scoped_office(principal, office)
    if status == "waiting":
        if mine:
            raise InvalidRequest("Nothing waiting has an owner: list it without 'mine'.")
        firsts, total = lists.waiting(session, office, limit, offset)
        items = _waiting_items(session, firsts)
    else:
        owner = principal.subject if mine else None
        found, total = lists.inspections(session, status, office, limit, offset, owner)
        items = _inspection_items(session, found, principal)
    return Envelope(data=items, meta=page_meta(total, limit, offset))


@router.get("/v1/inspections/{inspection_id}")
def get_inspection(
    inspection_id: InspectionId, principal: Reader, session: SessionDep
) -> Envelope[InspectionOut]:
    loaded = service.load(session, inspection_id, principal.office)
    return Envelope(data=inspection_out(session, loaded, principal))


@router.get("/v1/inspections/{inspection_id}/events")
def list_events(
    inspection_id: InspectionId, principal: Reader, session: SessionDep
) -> Envelope[list[EventOut]]:
    """The inspection's chain, in order, with whether it verifies and ends at the inspection's
    head."""
    row = service.get_row(session, inspection_id, principal.office)
    stored = service.stored_events(session, inspection_id)
    status = chain_status(inspection_id, stored, row.last_sequence, row.last_hash)
    events = [
        EventOut(
            sequence=item.sequence,
            kind=item.kind,
            payload=item.payload,
            actor=_hidden(principal, item.actor),
            at=item.at,
            previous_hash=item.previous_hash,
            hash=item.hash,
        )
        for item in stored
    ]
    meta = {"valid": status.valid, "first_invalid_sequence": status.first_invalid_sequence}
    return Envelope(data=events, meta=meta)


@router.post("/v1/inspections/{inspection_id}/events")
def write_event(
    inspection_id: InspectionId, body: EventIn, principal: Recorder, session: SessionDep
) -> Envelope[InspectionOut]:
    """Record a change to the draft; see ``docs/inspections.md`` for the kinds of event."""
    loaded = service.write(
        session,
        inspection_id,
        principal,
        body.expected_sequence,
        lambda state, context: decide(state, body.event, context),
    )
    return Envelope(data=inspection_out(session, loaded, principal))


@router.post("/v1/inspections/{inspection_id}/take-over")
def take_over(
    inspection_id: InspectionId, body: TakeOverIn, principal: Recorder, session: SessionDep
) -> Envelope[InspectionOut]:
    loaded = service.take_over(
        session, inspection_id, principal, body.expected_sequence, body.reason
    )
    return Envelope(data=inspection_out(session, loaded, principal))


@router.post("/v1/inspections/{inspection_id}/pause")
def pause(
    inspection_id: InspectionId, body: Seen, principal: Recorder, session: SessionDep
) -> Envelope[InspectionOut]:
    loaded = service.write(
        session, inspection_id, principal, body.expected_sequence, lambda state, ctx: Paused()
    )
    return Envelope(data=inspection_out(session, loaded, principal))


def _back_to_open(state: InspectionState) -> Resumed | PendingLeft:
    return PendingLeft() if state.status == "pending_external" else Resumed()


@router.post("/v1/inspections/{inspection_id}/resume")
def resume(
    inspection_id: InspectionId, body: Seen, principal: Recorder, session: SessionDep
) -> Envelope[InspectionOut]:
    """Back to ``open``, from ``paused`` or from ``pending_external``."""
    loaded = service.write(
        session,
        inspection_id,
        principal,
        body.expected_sequence,
        lambda state, ctx: _back_to_open(state),
    )
    return Envelope(data=inspection_out(session, loaded, principal))


@router.post("/v1/inspections/{inspection_id}/pending")
def pending(
    inspection_id: InspectionId, body: PendingIn, principal: Recorder, session: SessionDep
) -> Envelope[InspectionOut]:
    """Wait for something outside the inspection: a laboratory, an origin verification, a
    valuation query."""
    entered = PendingEntered(reason=body.reason, note=body.note, expected_on=body.expected_on)
    loaded = service.write(
        session, inspection_id, principal, body.expected_sequence, lambda state, ctx: entered
    )
    return Envelope(data=inspection_out(session, loaded, principal))


@router.post("/v1/inspections/{inspection_id}/suggest")
def suggest(
    inspection_id: InspectionId,
    body: SuggestIn,
    principal: Recorder,
    session: SessionDep,
    context: ContextDep,
    request: Request,
) -> Envelope[SuggestionOut]:
    """Ask the text-to-finding plugin what the officer's sentence describes. The exchange is
    recorded in the inspection, a failed call too, and its candidates are returned; none becomes
    a finding until the officer adds it (``findings_added`` with ``suggestion``)."""
    keys = context.keys
    runtime = suggesting.SuggestRuntime(
        settings=context.settings,
        http=context.http,
        issue_service_token=lambda plugin_id: (
            keys.issue_token(SERVICE_SUBJECT, plugin_id, [], SERVICE_TOKEN_TTL_SECONDS).token
        ),
        request_id=request.state.request_id,
        limit=context.suggest_limit,
    )
    asked = suggesting.Asked(body.text, body.locale, body.expected_sequence)
    loaded, suggestion = suggesting.suggest(session, inspection_id, principal, asked, runtime)
    return Envelope(data=SuggestionOut(sequence=loaded.state.sequence, suggestion=suggestion))
