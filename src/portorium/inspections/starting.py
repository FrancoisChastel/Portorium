"""Open an inspection on a decision, or on the oldest decision waiting ("start next").

Opening locks the decision's row, so two officers opening the same decision are served one after
the other: the second is told an inspection exists. The partial unique index on inspections is
the last guard. Opening records the versions of the finding taxonomy, the settings and the policy
in force, and is audited.
"""

from __future__ import annotations

from dataclasses import dataclass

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
)
from portorium.inspections import lists
from portorium.inspections.chain import GENESIS_HASH
from portorium.inspections.events import seal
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
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_service import active_taxonomy
from portorium.plugins.client import PluginCall

_OPENED_ON = {
    "decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "taxonomy_version",
    "settings_version",
    "policy_version",
}
"""What an inspection was opened on: stored on its row, and in the audit entry of its opening."""
MAX_SKIPPED = 5
"""How many waiting decisions "start next" passes over that another officer has just opened."""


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


def _locked_decision(session: Session, decision_id: str) -> Decision:
    statement = (
        select(Decision)
        .where(Decision.id == decision_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    decision = session.execute(statement).scalar_one_or_none()
    if decision is None:
        raise NotFound(f"Decision {decision_id} does not exist.")
    return decision


def _refuse_a_second_draft(session: Session, decision_id: str) -> None:
    existing = session.execute(
        select(Inspection.id).where(
            Inspection.decision_id == decision_id, Inspection.status != "signed"
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise InspectionExists(
            "This decision already has an inspection being drafted.",
            details={"inspection_id": existing},
        )


def _open(session: Session, decision: Decision, principal: Principal) -> Loaded:
    """Open an inspection on ``decision``, which the caller has locked."""
    snapshot = snapshot_of(decision.declaration, decision.id)
    ensure_office(principal, snapshot.office)
    _refuse_a_second_draft(session, decision.id)
    in_force = _in_force(session)
    on = OpenedOn(
        decision_id=decision.id,
        snapshot=snapshot,
        control_type=decision.control_type,
        reasons=instruction(session, decision).reasons,
        calls=[PluginCall.model_validate(call) for call in decision.plugin_calls],
    )
    payload = opened(on, in_force.taxonomy, in_force.settings, in_force.versions)
    now = utcnow()
    row = Inspection(
        id=new_id(),
        **payload.model_dump(include=_OPENED_ON),
        status="open",
        owner=principal.subject,
        opened_at=now,
        updated_at=now,
        closed_at=None,
        last_sequence=0,
        last_hash=GENESIS_HASH,
    )
    session.add(row)
    session.flush()
    event = seal(row.id, 1, payload, principal.subject, now, GENESIS_HASH)
    append(session, row, event, apply(None, event))
    details = payload.model_dump(include=_OPENED_ON) | {"event_sha256": event.hash}
    audit.append(session, principal.subject, OPENED, ENTITY, row.id, details)
    return load(session, row.id)


def open_inspection(session: Session, decision_id: str, principal: Principal) -> Loaded:
    return _open(session, _locked_decision(session, decision_id), principal)


def start_next(session: Session, principal: Principal, office: str | None) -> Loaded:
    """Open an inspection on the oldest decision waiting at ``office`` (the caller's own, when
    their token names one). A decision locked by another request is skipped; one that another
    officer opened between the search and the lock is passed over."""
    passed: set[str] = set()
    for _ in range(MAX_SKIPPED + 1):
        decision = lists.oldest_waiting(session, office, passed)
        if decision is None:
            break
        if not lists.has_inspection(session, decision.id):
            return _open(session, decision, principal)
        passed.add(decision.id)
    raise NothingWaiting("No declaration is waiting for an inspection.")
