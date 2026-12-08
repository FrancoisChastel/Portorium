"""Sign an inspection into its report.

Only the owner signs, only an open inspection, and only once nothing blocks it. Signing writes, in
one transaction and in this order:

1. the inspection's last event, ``signed``, naming the report and its revision;
2. the report row: the frozen inputs (the inspection as that event leaves it), their hash, the
   report's hash and the platform's signature, and the chain's head (the ``signed`` event);
3. the inspection, moved to ``signed`` with ``closed_at``, its head on the ``signed`` event;
4. the audit entry ``inspection.signed``, with the report's hash, the frozen inputs' hash and the
   chain's head.

On PostgreSQL the report can only be written while its inspection is not yet signed, and the
inspection only moves to ``signed`` once its report exists at the same head (migration 0006).

The frozen inputs are hashed, and the report built, from the JSON the database stores, not from
what was sent to it: PostgreSQL's JSONB does not keep every number as it came.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import literal, select, type_coerce
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.auth.keys import PlatformKeys
from portorium.auth.principal import Principal
from portorium.canonical import digest
from portorium.db import JSONType, utcnow
from portorium.errors import InspectionBlocked, InspectionNotOpen, InternalError
from portorium.inspections import lists
from portorium.inspections import service as inspections
from portorium.inspections.checks import blockers
from portorium.inspections.events import Event, Signed, seal
from portorium.inspections.reducer import apply
from portorium.inspections.state import InspectionState
from portorium.reports.builder import REPORT_BUILDER_VERSION, build_report, report_digest
from portorium.reports.frozen import Stamps, frozen_inputs
from portorium.reports.model import Report
from portorium.reports.orm import InspectionReport
from portorium.reports.reads import documents_at
from portorium.reports.render import RENDERER_VERSION
from portorium.reports.signature import ReportSignature, sign_report

logger = logging.getLogger(__name__)


def as_stored(session: Session, value: dict[str, Any]) -> dict[str, Any]:
    """``value`` as the database stores it in a JSON column, read back."""
    stored = session.scalar(select(type_coerce(literal(value, JSONType), JSONType)))
    if not isinstance(stored, dict):
        raise InternalError()
    return stored


def _ensure_signable(session: Session, loaded: inspections.Loaded) -> None:
    state, context = loaded.state, loaded.context
    if state.status != "open":
        raise InspectionNotOpen(f"The inspection is {state.status}; only an open one is signed.")
    newest = lists.newest_version(session, state.declaration_id)
    found = blockers(state, context.snapshot, context.taxonomy, context.settings, newest)
    if found:
        raise InspectionBlocked(
            "The inspection cannot be signed yet.",
            details=[problem.model_dump(mode="json") for problem in found],
        )


def _row(
    report_id: str,
    state: InspectionState,
    stored: dict[str, Any],
    report: Report,
    signature: ReportSignature,
) -> InspectionReport:
    signal = state.details.intelligence
    return InspectionReport(
        id=report_id,
        inspection_id=state.inspection_id,
        revision=state.revision,
        supersedes=None if state.revises is None else state.revises.report_id,
        declaration_id=state.declaration_id,
        declaration_version=state.declaration_version,
        decision_id=state.decision_id,
        controlling_decision_id=state.controlling_decision_id,
        office=state.office,
        result=report.result.code,
        intelligence_category=None if signal is None else signal.category,
        signed_by=state.owner,
        signed_at=state.updated_at,
        last_sequence=state.sequence,
        last_hash=state.hash,
        frozen_inputs=stored,
        frozen_inputs_sha256=digest(stored),
        report_builder_version=REPORT_BUILDER_VERSION,
        report_sha256=report_digest(report),
        key_id=signature.key_id,
        signature=signature.jws,
    )


def _ensure_stored_as_hashed(session: Session, row: InspectionReport) -> None:
    """The frozen inputs read back from the row are those that were hashed."""
    hashed = row.frozen_inputs_sha256
    session.refresh(row, attribute_names=["frozen_inputs"])
    if digest(row.frozen_inputs) != hashed:
        logger.error("report_inputs_changed_in_storage", extra={"report_id": row.id})
        raise InternalError()


def _audit(session: Session, row: InspectionReport) -> None:
    details = {
        "report_id": row.id,
        "revision": row.revision,
        "report_sha256": row.report_sha256,
        "frozen_inputs_sha256": row.frozen_inputs_sha256,
        "last_sequence": row.last_sequence,
        "last_hash": row.last_hash,
        "event_sha256": row.last_hash,
        "key_id": row.key_id,
    }
    audit.append(
        session, row.signed_by, inspections.SIGNED, inspections.ENTITY, row.inspection_id, details
    )


def _prepared(
    loaded: inspections.Loaded, actor: str, keys: PlatformKeys, session: Session
) -> tuple[Event, InspectionState, InspectionReport, Report]:
    """The ``signed`` event, the inspection after it, and the report row and report it gives."""
    state, context = loaded.state, loaded.context
    report_id = inspections.new_id()
    payload = Signed(report_id=report_id, revision=state.revision)
    event = seal(state.inspection_id, state.sequence + 1, payload, actor, utcnow(), state.hash)
    signed = apply(state, event)
    documents = documents_at(session, state.taxonomy_version, state.settings_version)
    stamps = Stamps(
        report_builder=REPORT_BUILDER_VERSION,
        renderer=RENDERER_VERSION,
        taxonomy_sha256=documents.taxonomy_sha256,
        settings_sha256=documents.settings_sha256,
    )
    stored = as_stored(session, frozen_inputs(signed, context.snapshot.documents, stamps))
    report = build_report(stored, documents.taxonomy, documents.settings)
    signature = sign_report(keys, report_id, report_digest(report))
    return event, signed, _row(report_id, signed, stored, report, signature), report


def sign(
    session: Session,
    inspection_id: str,
    principal: Principal,
    expected_sequence: int,
    keys: PlatformKeys,
) -> tuple[InspectionReport, Report]:
    """Sign the inspection into a new report, if the caller owns it, has seen its last event,
    and nothing blocks it. Returns the report row and the report."""
    loaded = inspections.locked(
        session, inspection_id, principal, expected_sequence, taking_over=False
    )
    _ensure_signable(session, loaded)
    event, signed, row, report = _prepared(loaded, principal.subject, keys, session)
    inspections.store_event(session, event)
    session.add(row)
    session.flush()
    _ensure_stored_as_hashed(session, row)
    loaded.row.closed_at = event.at
    inspections.move_head(session, loaded.row, event, signed)
    _audit(session, row)
    return row, report
