"""The lists of work: decisions waiting for an inspection, and inspections by status.

A decision waits when its outcome is a control (a control type other than its policy's default
and other than ``none``), it has no inspection yet, and it was lodged at the office asked for.
Waiting decisions come oldest first and carry no reason, nor any count of them, so nothing in the
list tells a declaration with no reason from one with several (ADR 0013); "start next" serves the
oldest, so none can be left for last.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import ColumnElement, Select, and_, exists, false, func, or_, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.policy_service import document_of
from portorium.inspections.orm import Inspection

ListStatus = Literal["waiting", "open", "paused", "pending_external"]
NO_CONTROL = "none"
_DECIDED_UNDER = ("active", "superseded")


def office_of_decision() -> ColumnElement[str]:
    """The office the decided declaration was lodged at, read from the stored snapshot."""
    office: ColumnElement[str] = Decision.declaration["office"].as_string()
    return office


def _controlled(session: Session) -> ColumnElement[bool]:
    """Decisions whose control type calls for an inspection under their own policy version."""
    policies = session.execute(
        select(PolicyVersion).where(PolicyVersion.status.in_(_DECIDED_UNDER))
    ).scalars()
    clauses = []
    for policy in policies:
        document = document_of(policy)
        controls = [code for code in document.control_types[1:] if code != NO_CONTROL]
        if controls:
            clauses.append(
                and_(Decision.policy_version == policy.version, Decision.control_type.in_(controls))
            )
    return or_(*clauses) if clauses else false()


def _waiting(session: Session, office: str | None) -> Select[Decision]:
    inspected = exists().where(Inspection.decision_id == Decision.id)
    statement = select(Decision).where(_controlled(session), ~inspected)
    if office is not None:
        statement = statement.where(office_of_decision() == office)
    return statement.order_by(Decision.decided_at, Decision.id)


def _count[*Ts](session: Session, statement: Select[*Ts]) -> int:
    counted = select(func.count()).select_from(statement.order_by(None).subquery())
    return int(session.execute(counted).scalar_one())


def waiting(
    session: Session, office: str | None, limit: int, offset: int
) -> tuple[list[Decision], int]:
    """Decisions waiting for an inspection, oldest first."""
    statement = _waiting(session, office)
    page = session.execute(statement.limit(limit).offset(offset)).scalars()
    return list(page), _count(session, statement)


def inspections(
    session: Session, status: str, office: str | None, limit: int, offset: int
) -> tuple[list[tuple[Inspection, Decision]], int]:
    """Inspections in ``status``, with their decisions, oldest opened first."""
    statement = (
        select(Inspection, Decision)
        .join(Decision, Decision.id == Inspection.decision_id)
        .where(Inspection.status == status)
        .order_by(Inspection.opened_at, Inspection.id)
    )
    if office is not None:
        statement = statement.where(Inspection.office == office)
    page = session.execute(statement.limit(limit).offset(offset)).all()
    return [(inspection, decision) for inspection, decision in page], _count(session, statement)


def oldest_waiting(session: Session, office: str | None, skip: set[str]) -> Decision | None:
    """The oldest waiting decision, locked. On PostgreSQL a decision another request has locked
    is skipped (``FOR UPDATE SKIP LOCKED``), so two officers starting at once never get the same
    one; SQLite has a single writer and ignores the lock."""
    statement = _waiting(session, office).limit(1)
    if skip:
        statement = statement.where(Decision.id.not_in(skip))
    statement = statement.with_for_update(skip_locked=True, of=Decision)
    found = session.execute(statement.execution_options(populate_existing=True)).scalars()
    return found.one_or_none()


def has_inspection(session: Session, decision_id: str) -> bool:
    statement = select(exists().where(Inspection.decision_id == decision_id))
    return bool(session.execute(statement).scalar())
