"""Take, store and read decisions.

The engine decides; this module gathers its arguments (policy, rules in
effect, plugin signals) and stores the result with everything needed to
recompute it later.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version as package_version
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.db import utcnow
from portorium.decisions.binding import DECISION_CREATED, ENTITY, bound_facts
from portorium.decisions.engine import DecisionResult, decide
from portorium.decisions.holding import ensure_in_order, held
from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.policy_service import active_policy, document_of
from portorium.decisions.reasons import Reason, reasons_for
from portorium.declarations.models import Declaration
from portorium.errors import (
    DeclarationConflict,
    InternalError,
    InvalidRequest,
    NoActivePolicy,
    NotFound,
    StoredDecisionUnreadable,
)
from portorium.index.service import write_index
from portorium.plugins.client import PluginCall, fetch_signals
from portorium.plugins.service import signal_providers
from portorium.rules.models import EffectiveRule
from portorium.rules.service import effective_rules
from portorium.settings import Settings

ENGINE_VERSION = package_version("portorium")
STORED_JSON = ("declaration", "result", "evaluated_rules", "plugin_calls")
"""The JSON columns of a decision, which its audit entry binds by hash."""
logger = logging.getLogger(__name__)


class DecisionSummary(BaseModel):
    """The outcome, for a caller that may know what was decided but not why."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    declaration_id: str
    declaration_version: int
    channel: str
    control_type: str
    policy_version: int
    decided_at: datetime


class DecisionOut(BaseModel):
    """The outcome with everything behind it: snapshot, rule hits, signals, random draw."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    declaration_id: str
    declaration_version: int
    declaration: dict[str, Any]
    policy_version: int
    channel: str
    control_type: str
    baseline_channel: str
    baseline_control_type: str
    result: dict[str, Any]
    evaluated_rules: list[dict[str, Any]]
    plugin_calls: list[dict[str, Any]]
    seed_id: str
    engine_version: str
    decided_at: datetime
    requested_by: str


class DecisionInstruction(BaseModel):
    """The officer view: the outcome as an instruction, why, and which services failed.

    It holds no field that records the random draw: no baseline, no basis, no draw, no reason's
    recommendation (ADR 0013), and neither what a standing holds nor the outcome it raised
    (ADR 0015). The outcome itself may follow from the draw, which is the inference ADR 0013
    accepts.
    """

    id: str
    declaration_id: str
    declaration_version: int
    decided_at: datetime
    channel: str
    control_type: str
    reasons: list[Reason]
    services_unavailable: list[str]
    """Plugins whose call did not succeed, so the officer knows what was not checked."""


@dataclass(frozen=True, slots=True)
class DecisionRuntime:
    """What a decision needs besides the database: the seed, the plugin
    allowlist and the way to reach plugins."""

    settings: Settings
    http: httpx.Client
    issue_service_token: Callable[[str], str]
    request_id: str


def find_decision(session: Session, declaration_id: str, version: int) -> Decision | None:
    return session.execute(
        select(Decision).where(
            Decision.declaration_id == declaration_id, Decision.declaration_version == version
        )
    ).scalar_one_or_none()


def current_office(session: Session, declaration_id: str) -> str | None:
    """Where a declaration is: the office its latest decided version was lodged at; ``None`` when
    it has none."""
    statement = (
        select(Decision.declaration)
        .where(Decision.declaration_id == declaration_id)
        .order_by(Decision.declaration_version.desc())
        .limit(1)
    )
    snapshot = session.execute(statement).scalar_one_or_none()
    return None if snapshot is None else str(snapshot.get("office", ""))


def at_office(session: Session, declaration_id: str, office: str | None) -> bool:
    """Whether a caller limited to ``office`` (none when ``None``) may see the declaration."""
    return office is None or current_office(session, declaration_id) == office


def get_decision(session: Session, decision_id: str, office: str | None = None) -> Decision:
    """The decision, provided the caller may see its declaration; another office's is not
    found."""
    decision = session.get(Decision, decision_id)
    if decision is None or not at_office(session, decision.declaration_id, office):
        raise NotFound(f"Decision {decision_id} does not exist.")
    return decision


def list_for_declaration(
    session: Session, declaration_id: str, limit: int, office: str | None = None
) -> list[Decision]:
    """Its decisions, newest version first; none for another office's declaration."""
    if not at_office(session, declaration_id, office):
        return []
    statement = (
        select(Decision)
        .where(Decision.declaration_id == declaration_id)
        .order_by(Decision.declaration_version.desc())
        .limit(limit)
    )
    return list(session.execute(statement).scalars())


def _unexplainable(decision: Decision, problem: str) -> InternalError:
    """Without its stored result and policy, a decision's reasons cannot be filtered, so nothing
    is shown. The log names the decision; the client gets the usual internal error."""
    logger.error(
        "decision_unexplainable",
        extra={
            "decision_id": decision.id,
            "policy_version": decision.policy_version,
            "problem": problem,
        },
    )
    return InternalError()


def instruction(session: Session, decision: Decision) -> DecisionInstruction:
    """The officer view, computed from the stored result and the stored policy version."""
    policy = session.get(PolicyVersion, decision.policy_version)
    if policy is None:
        raise _unexplainable(decision, "policy_missing")
    try:
        document = document_of(policy)
        result = DecisionResult.model_validate(decision.result)
        calls = [PluginCall.model_validate(call) for call in decision.plugin_calls]
    except (ValidationError, TypeError):
        raise _unexplainable(decision, "inputs_unreadable") from None
    return DecisionInstruction(
        id=decision.id,
        declaration_id=decision.declaration_id,
        declaration_version=decision.declaration_version,
        decided_at=decision.decided_at,
        channel=decision.channel,
        control_type=decision.control_type,
        reasons=reasons_for(result.rule_hits, result.signals, document, result.standing),
        services_unavailable=sorted({call.plugin_id for call in calls if call.status != "ok"}),
    )


def _stored_declaration(existing: Decision) -> Declaration:
    """The snapshot of a stored decision, read back through the model.

    Every snapshot the core stores reads back (``stored_snapshot``), so a
    failure here means the row or the model changed since: it is logged for
    an operator and reported, never left to become a bare server error.
    """
    try:
        return Declaration.model_validate(existing.declaration)
    except ValidationError:
        logger.error(
            "stored_decision_unreadable",
            extra={
                "decision_id": existing.id,
                "declaration_id": existing.declaration_id,
                "declaration_version": existing.declaration_version,
            },
        )
        raise StoredDecisionUnreadable(
            "The decision stored for this declaration version cannot be read back. "
            "An operator has to examine it.",
            details={"decision_id": existing.id},
        ) from None


def _replayed(existing: Decision, declaration: Declaration) -> Decision:
    """The stored decision, provided it was taken on the same content.

    Both sides go through the model, so ``"10000"`` and ``10000.0`` are the
    same declaration and a changed value is not.
    """
    if _stored_declaration(existing) != declaration:
        raise DeclarationConflict(
            "A decision already exists for this declaration version with different content. "
            "An amendment must carry a higher version."
        )
    return existing


def _ensure_accepted_references(declaration: Declaration, schemes: Collection[str]) -> None:
    """Refuse document references whose scheme this deployment does not accept.

    The canonical model accepts any URI that is a stable reference. Which
    schemes are acceptable is a deployment setting, and the model is pure and
    has none; it also reads stored snapshots, which must stay valid whatever
    the setting becomes. So the check is made where a declaration version is
    decided for the first time, and reported like any other invalid field. A
    version already decided is answered from what was stored, as before.
    """
    accepted = ", ".join(schemes) or "none"
    details = [
        {
            "path": f"body.documents.{index}.reference",
            "message": f"The reference must use an accepted URI scheme: {accepted}.",
        }
        for index, document in enumerate(declaration.documents)
        if document.reference is not None and document.reference.scheme not in schemes
    ]
    if details:
        raise InvalidRequest("The request is not valid.", details=details)


def stored_snapshot(declaration: Declaration) -> dict[str, Any]:
    """The declaration as a decision stores it, provided it reads back unchanged.

    A snapshot is never changed after it is stored, and resubmission and
    verification read it back through the model. One that would not read back
    as the same declaration would leave its decision unverifiable for ever, so
    it is refused before anything is stored.
    """
    snapshot = declaration.model_dump(mode="json")
    try:
        reads_back = Declaration.model_validate(snapshot) == declaration
    except ValidationError:
        reads_back = False
    if not reads_back:
        logger.warning(
            "unstable_declaration_snapshot",
            extra={
                "declaration_id": declaration.declaration_id,
                "declaration_version": declaration.version,
            },
        )
        raise InvalidRequest(
            "The declaration does not read back unchanged once normalised, so it cannot be stored."
        )
    return snapshot


def _new_decision(
    declaration: Declaration,
    snapshot: dict[str, Any],
    policy_version: int,
    rules: list[EffectiveRule],
    calls: list[PluginCall],
    result: DecisionResult,
    actor: str,
    decided_at: datetime,
) -> Decision:
    return Decision(
        id=str(uuid.uuid4()),
        declaration_id=declaration.declaration_id,
        declaration_version=declaration.version,
        declaration=snapshot,
        policy_version=policy_version,
        channel=result.outcome.channel,
        control_type=result.outcome.control_type,
        baseline_channel=result.baseline.channel,
        baseline_control_type=result.baseline.control_type,
        unheld_control_type=None if result.unheld is None else result.unheld.control_type,
        result=result.model_dump(mode="json"),
        evaluated_rules=[{"rule_id": rule.rule_id, "version": rule.version} for rule in rules],
        plugin_calls=[call.model_dump(mode="json") for call in calls],
        seed_id=result.random.seed_id,
        engine_version=ENGINE_VERSION,
        decided_at=decided_at,
        requested_by=actor,
    )


def _store(
    session: Session, decision: Decision, declaration: Declaration, policy: PolicyDocument
) -> tuple[Decision, bool]:
    """Insert the decision, its audit entry and its index rows together, under the chain's lock
    that ``create_decision`` took.

    If another request decided the same declaration version first, the
    unique constraint rejects this insert; that request's decision is the
    one that stands. The chain's lock serialises decisions, so writers meet
    the shared rule set in order.

    The JSON columns are read back before anything is derived from them: the
    database may not keep every number as it came (PostgreSQL's JSONB turns
    ``-0.0`` into ``0.0`` and ``1e+22`` into an integer), and the audit entry
    must bind the hashes verification will compute from the stored row.
    """
    try:
        session.add(decision)
        session.flush()
        session.refresh(decision, attribute_names=list(STORED_JSON))
        audit.append(
            session,
            decision.requested_by,
            DECISION_CREATED,
            ENTITY,
            decision.id,
            bound_facts(decision),
        )
        write_index(session, decision, policy.signal_thresholds)
    except IntegrityError:
        session.rollback()
        winner = find_decision(session, declaration.declaration_id, declaration.version)
        if winner is None:
            raise
        return _replayed(winner, declaration), False
    return decision, True


def create_decision(
    session: Session, declaration: Declaration, actor: str, runtime: DecisionRuntime
) -> tuple[Decision, bool]:
    """Decide a declaration version once. Returns the decision and whether it is new.

    Versions are decided in order (``409 version_out_of_order`` otherwise), and each is held at
    what its lower versions were given (ADR 0015)."""
    policy = active_policy(session)
    if policy is None:
        raise NoActivePolicy("No decision policy is active.")
    existing = find_decision(session, declaration.declaration_id, declaration.version)
    if existing is not None:
        return _replayed(existing, declaration), False
    ensure_in_order(session, declaration.declaration_id, declaration.version)
    _ensure_accepted_references(declaration, runtime.settings.document_reference_schemes)
    snapshot = stored_snapshot(declaration)
    decided_at = utcnow()
    policy_version, document = policy.version, document_of(policy)
    rules = effective_rules(session, declaration, decided_at)
    providers, skipped = signal_providers(session, runtime.settings)
    # Nothing has been written yet: this only ends the read transaction, so no
    # database connection is held while plugins are being called.
    session.commit()
    signals, answered = fetch_signals(
        providers, declaration, runtime.request_id, runtime.issue_service_token, runtime.http
    )
    calls = sorted([*skipped, *answered], key=lambda call: call.plugin_id)
    settings = runtime.settings
    result = decide(
        declaration,
        rules,
        signals,
        document,
        settings.sampling_seed_bytes,
        settings.sampling_seed_id,
    )
    # The chain's lock is held from here to the commit. Another request may have decided this
    # version, or a higher one, while plugins answered: a version decided is a replay first.
    audit.lock(session)
    existing = find_decision(session, declaration.declaration_id, declaration.version)
    if existing is not None:
        return _replayed(existing, declaration), False
    result = held(session, declaration.declaration_id, declaration.version, result, document)
    decision = _new_decision(
        declaration, snapshot, policy_version, rules, calls, result, actor, decided_at
    )
    return _store(session, decision, declaration, document)
