"""Open an inspection of a declaration, directly or with "start next".

An inspection is opened on the declaration's latest decided version and follows its controlling
decision (``controlling``). Opening locks one decision row per declaration, ``FOR NO KEY UPDATE``:
the first version with a control outcome, which is also the row "start next" locks, or the latest
version when none has a control outcome. So two officers opening the same declaration are served
one after the other, and the second is told an inspection exists; the partial unique index on
inspections is the last guard. Opening records how it was opened, the versions of the finding
taxonomy, the settings and the policy in force, and is audited.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.auth.principal import Principal
from portorium.configuration.document import SettingsDocument
from portorium.configuration.service import active_version
from portorium.db import utcnow
from portorium.decisions.orm import Decision
from portorium.decisions.policy_service import active_policy
from portorium.decisions.service import instruction
from portorium.errors import (
    InspectionExists,
    NoActivePolicy,
    NoActiveSettings,
    NoActiveTaxonomy,
    NotFound,
    NothingWaiting,
    ReportExists,
)
from portorium.inspections import controlling, lists
from portorium.inspections.chain import GENESIS_HASH
from portorium.inspections.events import Opened, OpenedAsRevision, seal
from portorium.inspections.opening import OpenedOn, Versions, opened
from portorium.inspections.orm import Inspection
from portorium.inspections.reducer import apply
from portorium.inspections.service import (
    ENTITY,
    OPENED,
    Loaded,
    append,
    ensure_office,
    load,
    new_id,
    snapshot_of,
)
from portorium.inspections.state import Opening
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_service import active_taxonomy
from portorium.plugins.client import PluginCall
from portorium.reports.reads import latest_of

_OPENED_ON = {
    "decision_id",
    "controlling_decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "taxonomy_version",
    "settings_version",
    "policy_version",
}
"""What an inspection was opened on: stored on its row, and in the audit entry of its opening."""


@dataclass(frozen=True, slots=True)
class _InForce:
    taxonomy: TaxonomyDocument
    settings: SettingsDocument
    versions: Versions


def _in_force(session: Session) -> _InForce:
    taxonomy, settings = active_taxonomy(session), active_version(session)
    policy = active_policy(session)
    if taxonomy is None:
        raise NoActiveTaxonomy("No finding taxonomy is active, so findings cannot be recorded.")
    if settings is None:
        raise NoActiveSettings("No settings are active, so the checklist is unknown.")
    if policy is None:
        raise NoActivePolicy("No decision policy is active.")
    return _InForce(
        TaxonomyDocument.model_validate(taxonomy.document),
        SettingsDocument.model_validate(settings.document),
        Versions(taxonomy=taxonomy.version, settings=settings.version, policy=policy.version),
    )


def _lock(session: Session, decision_id: str) -> None:
    statement = (
        select(Decision.id).where(Decision.id == decision_id).with_for_update(key_share=True)
    )
    session.execute(statement)


def refuse_a_second_draft(session: Session, declaration_id: str) -> None:
    existing = session.execute(
        select(Inspection.id).where(
            Inspection.declaration_id == declaration_id, Inspection.status != "signed"
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise InspectionExists(
            "This declaration already has an inspection being drafted.",
            details={"inspection_id": existing},
        )


def _refuse_a_signed_declaration(session: Session, declaration_id: str) -> None:
    """A declaration is inspected once; a correction after signing is a revision of its report."""
    latest = latest_of(session, declaration_id)
    if latest is not None:
        raise ReportExists(
            "This declaration's inspection is signed: revise its report to correct it.",
            details={"report_id": latest.id},
        )


def _opened_on(session: Session, declaration_id: str) -> tuple[OpenedOn, bool]:
    """What the declaration's inspection opens on now, and whether any version has a control."""
    rows = {row.id: row for row in lists.decisions_of(session, [declaration_id])[declaration_id]}
    versions = lists.versions(rows.values(), lists.policies(session))
    latest = rows[controlling.latest(versions).decision_id]
    strictest = rows[controlling.controlling(versions).decision_id]
    on = OpenedOn(
        decision_id=latest.id,
        snapshot=snapshot_of(latest.declaration, latest.id),
        controlling_decision_id=strictest.id,
        control_type=strictest.control_type,
        reasons=instruction(session, strictest).reasons,
        calls=[PluginCall.model_validate(call) for call in latest.plugin_calls],
    )
    return on, controlling.first_controlled(versions) is not None


def store_opened(
    session: Session,
    payload: Opened | OpenedAsRevision,
    actor: str,
    action: str,
    details: Mapping[str, Any],
) -> Inspection:
    """Create the inspection, open and owned by ``actor``, with ``payload`` as its first event,
    and audit ``action`` with what it was opened on, ``details`` and the event's hash."""
    now = utcnow()
    row = Inspection(
        id=new_id(),
        **payload.model_dump(include=_OPENED_ON),
        status="open",
        owner=actor,
        opened_at=now,
        updated_at=now,
        closed_at=None,
        last_sequence=0,
        last_hash=GENESIS_HASH,
    )
    session.add(row)
    session.flush()
    event = seal(row.id, 1, payload, actor, now, GENESIS_HASH)
    append(session, row, event, apply(None, event))
    audited = payload.model_dump(include=_OPENED_ON) | dict(details) | {"event_sha256": event.hash}
    audit.append(session, actor, action, ENTITY, row.id, audited)
    return row


def _open(session: Session, declaration_id: str, principal: Principal, opening: Opening) -> Loaded:
    """Open an inspection of a declaration whose lock row the caller holds."""
    refuse_a_second_draft(session, declaration_id)
    _refuse_a_signed_declaration(session, declaration_id)
    on, has_control = _opened_on(session, declaration_id)
    ensure_office(principal, on.snapshot.office)
    in_force = _in_force(session)
    marked = opening.model_copy(update={"officer_initiated": not has_control})
    payload = opened(on, marked, in_force.taxonomy, in_force.settings, in_force.versions)
    how = marked.model_dump(include={"via", "reason", "note"})
    row = store_opened(session, payload, principal.subject, OPENED, how)
    return load(session, row.id)


def open_inspection(
    session: Session, decision_id: str, principal: Principal, opening: Opening
) -> Loaded:
    """Open an inspection of the declaration ``decision_id`` belongs to, whatever its version."""
    decision = session.get(Decision, decision_id)
    if decision is None:
        raise NotFound(f"Decision {decision_id} does not exist.")
    known = lists.policies(session)
    versions = lists.versions(
        lists.decisions_of(session, [decision.declaration_id])[decision.declaration_id], known
    )
    lock_row = controlling.first_controlled(versions) or controlling.latest(versions)
    _lock(session, lock_row.decision_id)
    return _open(session, decision.declaration_id, principal, opening)


def start_next(session: Session, principal: Principal, office: str | None) -> Loaded:
    """Open an inspection of the oldest declaration waiting at ``office`` (the caller's own, when
    their token names one). A declaration another request has locked is skipped; one that another
    officer opened between the search and the lock is passed over, until none is left."""
    passed: set[str] = set()
    while (first := lists.oldest_waiting(session, office, passed)) is not None:
        passed.add(first.declaration_id)
        if not lists.has_inspection(session, first.declaration_id):
            return _open(session, first.declaration_id, principal, Opening(via="next"))
    raise NothingWaiting("No declaration is waiting for an inspection.")
