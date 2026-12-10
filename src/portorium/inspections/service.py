"""Open, read and write inspections.

An inspection is stored as the head row and its events. Reading one verifies its chain, folds its
events and checks that the head row agrees with the fold; a write does the same under a lock on the
row, checks who writes and what they last saw, applies the new event and appends it. Drafting never
touches the global audit log, whose lock serialises every audited write: only opening (of a first
draft or of a revision), taking over and signing are audited.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.orm import AuditEntry
from portorium.audit.service import recomputed_hash
from portorium.auth.principal import Principal
from portorium.configuration.document import SettingsDocument
from portorium.configuration.service import get_version as get_settings_version
from portorium.db import utcnow
from portorium.decisions.orm import Decision
from portorium.decisions.policy_service import document_of, get_policy
from portorium.declarations.models import Declaration
from portorium.errors import (
    ApiError,
    InspectionChanged,
    InspectionNotOpen,
    InspectionUnreadable,
    NotFound,
    NotOwner,
    OutsideOffice,
    StoredDecisionUnreadable,
)
from portorium.inspections.chain import chain_status
from portorium.inspections.commands import Context
from portorium.inspections.events import (
    Event,
    Payload,
    TakenOver,
    parse_payload,
    seal,
    stored_payload,
)
from portorium.inspections.orm import Inspection, InspectionEvent
from portorium.inspections.reducer import apply, fold
from portorium.inspections.state import InspectionState
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_service import get_taxonomy

ENTITY = "inspection"
OPENED, TAKEN_OVER = "inspection.opened", "inspection.taken_over"
REVISION_OPENED, SIGNED = "inspection.revision_opened", "inspection.signed"
_AUDITED_KINDS = {
    "opened": OPENED,
    "opened_as_revision": REVISION_OPENED,
    "taken_over": TAKEN_OVER,
    "signed": SIGNED,
}
"""The events whose hash the audit log records."""
logger = logging.getLogger(__name__)

Decide = Callable[[InspectionState, Context], Payload]
"""Turns what the caller asked for into the event to store, given the current draft."""


@dataclass(frozen=True, slots=True)
class Loaded:
    row: Inspection
    events: Sequence[Event]
    state: InspectionState
    context: Context
    decision: Decision
    """The version the inspection was opened on."""
    controlling: Decision
    """The decision whose instruction the inspection follows."""


def ensure_office(principal: Principal, office: str) -> None:
    """A caller whose token names an office works only on declarations lodged there."""
    if principal.office is not None and principal.office != office:
        raise OutsideOffice("This declaration was lodged at another office than yours.")


def snapshot_of(declaration: dict[str, Any], decision_id: str) -> Declaration:
    try:
        return Declaration.model_validate(declaration)
    except ValidationError:
        logger.error("stored_decision_unreadable", extra={"decision_id": decision_id})
        raise StoredDecisionUnreadable(
            "The decision's declaration cannot be read back. An operator has to examine it.",
            details={"decision_id": decision_id},
        ) from None


def _unreadable(row: Inspection, problem: str) -> InspectionUnreadable:
    logger.error("inspection_unreadable", extra={"inspection_id": row.id, "problem": problem})
    return InspectionUnreadable(
        "This inspection's events do not verify. An operator has to examine it.",
        details={"inspection_id": row.id},
    )


def _context(session: Session, row: Inspection, decision: Decision) -> Context:
    taxonomy = get_taxonomy(session, row.taxonomy_version).document
    settings = get_settings_version(session, row.settings_version).document
    return Context(
        snapshot=snapshot_of(decision.declaration, decision.id),
        taxonomy=TaxonomyDocument.model_validate(taxonomy),
        settings=SettingsDocument.model_validate(settings),
        policy=document_of(get_policy(session, row.policy_version)),
    )


def _row(session: Session, inspection_id: str, office: str | None, *, lock: bool) -> Inspection:
    """The inspection, if the caller may see it: one whose token names an office sees only that
    office's inspections, and another's is not found."""
    statement = select(Inspection).where(Inspection.id == inspection_id)
    if office is not None:
        statement = statement.where(Inspection.office == office)
    if lock:
        statement = statement.with_for_update(key_share=True).execution_options(
            populate_existing=True
        )
    row = session.execute(statement).scalar_one_or_none()
    if row is None:
        raise NotFound(f"Inspection {inspection_id} does not exist.")
    return row


def get_row(session: Session, inspection_id: str, office: str | None = None) -> Inspection:
    return _row(session, inspection_id, office, lock=False)


def stored_events(session: Session, inspection_id: str) -> list[InspectionEvent]:
    statement = (
        select(InspectionEvent)
        .where(InspectionEvent.inspection_id == inspection_id)
        .order_by(InspectionEvent.sequence)
        .execution_options(populate_existing=True)
    )
    return list(session.execute(statement).scalars())


def _typed(stored: InspectionEvent) -> Event:
    payload = parse_payload(stored.kind, stored.payload)
    return Event(
        stored.inspection_id,
        stored.sequence,
        payload,
        stored.actor,
        stored.at,
        stored.previous_hash,
        stored.hash,
    )


_HEAD = (
    "decision_id",
    "controlling_decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "status",
    "owner",
)
_VERSIONS = ("taxonomy_version", "settings_version", "policy_version")


def _agrees(row: Inspection, state: InspectionState) -> bool:
    """The head row says what the fold of its events says."""
    fields = (*_HEAD, *_VERSIONS)
    return all(getattr(row, name) == getattr(state, name) for name in fields) and (
        row.last_sequence,
        row.last_hash,
    ) == (state.sequence, state.hash)


def _audited(session: Session, inspection_id: str, events: Sequence[Event]) -> bool:
    """The opening and every take-over are the events the audit log recorded.

    Without it, someone able to write the tables could rewrite a chain from its first event, or
    add a take-over, and leave a chain that verifies. The audit entries are chained themselves.
    """
    entries = session.execute(
        select(AuditEntry)
        .where(AuditEntry.entity_type == ENTITY, AuditEntry.entity_id == inspection_id)
        .order_by(AuditEntry.seq)
    ).scalars()
    recorded = set()
    for entry in entries:
        if entry.hash != recomputed_hash(entry):
            return False
        recorded.add((entry.action, entry.details.get("event_sha256")))
    owners = [event for event in events if event.kind in _AUDITED_KINDS]
    return all((_AUDITED_KINDS[event.kind], event.hash) in recorded for event in owners)


def load(
    session: Session, inspection_id: str, office: str | None = None, *, lock: bool = False
) -> Loaded:
    """The inspection with its events folded, or ``InspectionUnreadable`` when its chain does
    not verify or does not end at its head, does not fold, disagrees with its head, or does not
    start (or change hands) where the audit log says."""
    row = _row(session, inspection_id, office, lock=lock)
    stored = stored_events(session, row.id)
    if not chain_status(row.id, stored, row.last_sequence, row.last_hash).valid:
        raise _unreadable(row, "chain_broken")
    try:
        events = [_typed(item) for item in stored]
        state = fold(events)
    except (ValidationError, ApiError):
        raise _unreadable(row, "events_do_not_fold") from None
    if not _agrees(row, state):
        raise _unreadable(row, "head_disagrees")
    if not _audited(session, row.id, events):
        raise _unreadable(row, "not_the_audited_chain")
    decision = session.get(Decision, row.decision_id)
    controlling = session.get(Decision, row.controlling_decision_id)
    if decision is None or controlling is None:
        raise _unreadable(row, "decision_missing")
    context = _context(session, row, decision)
    return Loaded(row, events, state, context, decision, controlling)


def store_event(session: Session, event: Event) -> None:
    session.add(
        InspectionEvent(
            inspection_id=event.inspection_id,
            sequence=event.sequence,
            kind=event.kind,
            payload=stored_payload(event.payload),
            actor=event.actor,
            at=event.at,
            previous_hash=event.previous_hash,
            hash=event.hash,
        )
    )
    session.flush()


def move_head(session: Session, row: Inspection, event: Event, state: InspectionState) -> None:
    """Move the inspection's head to ``event``, which is stored, and its status and owner to
    ``state``'s."""
    row.status = state.status
    row.owner = state.owner
    row.updated_at = event.at
    row.last_sequence = event.sequence
    row.last_hash = event.hash
    session.flush()


def append(session: Session, row: Inspection, event: Event, state: InspectionState) -> None:
    """Store ``event`` and move the head to it. The event is flushed first: on PostgreSQL the
    head may only name an event that exists."""
    store_event(session, event)
    move_head(session, row, event, state)


def locked(
    session: Session,
    inspection_id: str,
    principal: Principal,
    expected_sequence: int,
    *,
    taking_over: bool,
) -> Loaded:
    """The inspection, locked, provided the caller may write to it and has seen its last event."""
    loaded = load(session, inspection_id, principal.office, lock=True)
    ensure_writable(loaded.row, principal, expected_sequence, taking_over=taking_over)
    return loaded


def ensure_writable(
    row: Inspection, principal: Principal, expected_sequence: int, *, taking_over: bool = False
) -> None:
    """The caller may write to the inspection: it is not signed, they own it (unless they take
    it over), and they have seen its last event."""
    if row.status == "signed":
        raise InspectionNotOpen("The inspection is signed and can no longer change.")
    if not taking_over and row.owner != principal.subject:
        raise NotOwner("Only the officer who owns the inspection can write to it.")
    if expected_sequence != row.last_sequence:
        raise InspectionChanged(
            "The inspection has changed since you last read it. Reload it and try again.",
            details={"current_sequence": row.last_sequence},
        )


def _appended(session: Session, loaded: Loaded, payload: Payload, actor: str) -> Loaded:
    """Apply ``payload`` as the next event, then store it."""
    state = loaded.state
    event = seal(loaded.row.id, state.sequence + 1, payload, actor, utcnow(), state.hash)
    changed = apply(state, event)
    append(session, loaded.row, event, changed)
    return Loaded(
        loaded.row,
        [*loaded.events, event],
        changed,
        loaded.context,
        loaded.decision,
        loaded.controlling,
    )


def write(
    session: Session,
    inspection_id: str,
    principal: Principal,
    expected_sequence: int,
    decide: Decide,
) -> Loaded:
    """Append the event ``decide`` makes of the request, if the caller owns the inspection and
    has seen its last event."""
    loaded = locked(session, inspection_id, principal, expected_sequence, taking_over=False)
    return _appended(session, loaded, decide(loaded.state, loaded.context), principal.subject)


def take_over(
    session: Session, inspection_id: str, principal: Principal, expected_sequence: int, reason: str
) -> Loaded:
    """Make the caller the owner, with a written reason; audited."""
    loaded = locked(session, inspection_id, principal, expected_sequence, taking_over=True)
    previous = loaded.state.owner
    written = _appended(session, loaded, TakenOver(reason=reason), principal.subject)
    details = {
        "previous_owner": previous,
        "reason": reason,
        "sequence": written.state.sequence,
        "event_sha256": written.state.hash,
    }
    audit.append(session, principal.subject, TAKEN_OVER, ENTITY, inspection_id, details)
    return written


def new_id() -> str:
    return str(uuid.uuid4())
