"""The lists of work: declarations waiting for an inspection, and inspections by status.

A declaration waits when one of its decided versions is controlled (its outcome is a control: a
control type other than its policy's default and other than ``none``, and so was its own outcome
before a standing held it, ADR 0015) and no report covers it, it has no inspection being drafted,
and it was lodged at the office asked for. A report covers the version it inspected
and every earlier one, so a declaration whose inspection is signed waits again when a version with
a control outcome is decided after the version its last report inspected; "start next" then opens
it as the next revision. It waits since its first controlled version not covered, oldest first,
and nothing in the list names its reasons or counts them, so nothing tells a declaration with no
reason from one with several (ADR 0013); "start next" serves the oldest, so none can be left for
last.

The query reads one row per waiting declaration, the decision of that version. Partial indexes
leave out decisions without control, and on PostgreSQL one on the declaration's office serves the
list of an office (migration 0005).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Any, Literal

from sqlalchemy import (
    ColumnElement,
    Select,
    SQLColumnExpression,
    and_,
    exists,
    false,
    func,
    literal_column,
    or_,
)
from sqlalchemy import select as query
from sqlalchemy.orm import Session, aliased

from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.policy_service import document_of
from portorium.inspections.controlling import NO_CONTROL, Version
from portorium.inspections.orm import Inspection
from portorium.reports.orm import InspectionReport

ListStatus = Literal["waiting", "open", "paused", "pending_external"]
UNHELD, STANDING = "unheld", "standing"
"""The keys of a decision's result that a standing adds (ADR 0015)."""
_DECIDED_UNDER = ("active", "superseded")
Earlier = aliased(Decision, name="earlier")


def policies(session: Session) -> dict[int, PolicyDocument]:
    """Every policy version a decision can have been taken under."""
    rows = session.execute(
        query(PolicyVersion).where(PolicyVersion.status.in_(_DECIDED_UNDER))
    ).scalars()
    return {row.version: document_of(row) for row in rows}


def _unheld_control_type(entity: type[Decision]) -> ColumnElement[str]:
    """The control type before a standing held it: ``result.unheld``'s, or the outcome's when no
    standing did (every decision stored before ADR 0015)."""
    unheld: ColumnElement[str] = entity.result[(UNHELD, "control_type")].as_string()
    return func.coalesce(unheld, entity.control_type)


def _controlled(entity: type[Decision], known: dict[int, PolicyDocument]) -> ColumnElement[bool]:
    """Decisions whose control type calls for an inspection under their own policy version, and
    whose control type before a standing held them did too (``controlling.controlled``).
    ``control_type <> 'none'`` is stated literally, so the partial indexes apply."""
    unheld = _unheld_control_type(entity)
    clauses = [
        and_(
            entity.policy_version == version,
            entity.control_type.in_(controls),
            unheld.in_(controls),
        )
        for version, document in known.items()
        if (controls := [code for code in document.control_types[1:] if code != NO_CONTROL])
    ]
    return and_(entity.control_type != NO_CONTROL, or_(*clauses) if clauses else false())


def _office(session: Session) -> ColumnElement[str]:
    """The declaration's office, written as the PostgreSQL index on it is."""
    if session.get_bind().dialect.name == "postgresql":
        return literal_column("(decisions.declaration ->> 'office')")
    office: ColumnElement[str] = Decision.declaration["office"].as_string()
    return office


def _reported(
    declaration_id: SQLColumnExpression[str] | str, version: SQLColumnExpression[int] | int
) -> ColumnElement[bool]:
    """A report of the declaration inspected this version or a later one."""
    return exists().where(
        InspectionReport.declaration_id == declaration_id,
        InspectionReport.declaration_version >= version,
    )


def _drafted(declaration_id: SQLColumnExpression[str] | str) -> ColumnElement[bool]:
    return exists().where(
        Inspection.declaration_id == declaration_id, Inspection.status != "signed"
    )


def _waiting(
    session: Session, known: dict[int, PolicyDocument], office: str | None
) -> Select[Decision]:
    """For each waiting declaration, its first controlled version no report covers, oldest
    first."""
    earlier_waiting = exists().where(
        Earlier.declaration_id == Decision.declaration_id,
        Earlier.declaration_version < Decision.declaration_version,
        _controlled(Earlier, known),
        ~_reported(Earlier.declaration_id, Earlier.declaration_version),
    )
    statement = query(Decision).where(
        _controlled(Decision, known),
        ~_reported(Decision.declaration_id, Decision.declaration_version),
        ~earlier_waiting,
        ~_drafted(Decision.declaration_id),
    )
    if office is not None:
        statement = statement.where(_office(session) == office)
    return statement.order_by(Decision.decided_at, Decision.declaration_id)


def _count[*Ts](session: Session, statement: Select[*Ts]) -> int:
    counted = query(func.count()).select_from(statement.order_by(None).subquery())
    return int(session.execute(counted).scalar_one())


def waiting(
    session: Session, office: str | None, limit: int, offset: int
) -> tuple[list[Decision], int]:
    """For each waiting declaration, the decision of its first controlled version."""
    statement = _waiting(session, policies(session), office)
    page = session.execute(statement.limit(limit).offset(offset)).scalars()
    return list(page), _count(session, statement)


def inspections(
    session: Session, status: str, office: str | None, limit: int, offset: int
) -> tuple[list[Inspection], int]:
    """Inspections in ``status``, oldest opened first."""
    statement = (
        query(Inspection)
        .where(Inspection.status == status)
        .order_by(Inspection.opened_at, Inspection.id)
    )
    if office is not None:
        statement = statement.where(Inspection.office == office)
    page = session.execute(statement.limit(limit).offset(offset)).scalars()
    return list(page), _count(session, statement)


def oldest_waiting(
    session: Session, office: str | None, passed: Collection[str]
) -> Decision | None:
    """The first controlled version of the oldest waiting declaration, locked
    (``FOR NO KEY UPDATE``). On PostgreSQL a row another request has locked is skipped
    (``SKIP LOCKED``), so two officers starting at once never get the same declaration; SQLite
    has a single writer and ignores the lock."""
    statement = _waiting(session, policies(session), office).limit(1)
    if passed:
        statement = statement.where(Decision.declaration_id.not_in(passed))
    statement = statement.with_for_update(key_share=True, skip_locked=True, of=Decision)
    found = session.execute(statement.execution_options(populate_existing=True)).scalars()
    return found.one_or_none()


def still_waiting(session: Session, waiting: Decision) -> bool:
    """Whether the declaration still waits since ``waiting``: no draft was opened and no report
    signed since it was found."""
    reported = _reported(waiting.declaration_id, waiting.declaration_version)
    taken = or_(_drafted(waiting.declaration_id), reported)
    return not session.execute(query(taken)).scalar()


def decisions_of(session: Session, declaration_ids: Iterable[str]) -> dict[str, list[Decision]]:
    """Every decided version of each declaration, by version."""
    ids = list(dict.fromkeys(declaration_ids))
    found: dict[str, list[Decision]] = {declaration_id: [] for declaration_id in ids}
    if not ids:
        return found
    rows = session.execute(
        query(Decision)
        .where(Decision.declaration_id.in_(ids))
        .order_by(Decision.declaration_id, Decision.declaration_version)
    ).scalars()
    for row in rows:
        found[row.declaration_id].append(row)
    return found


def _version(decision: Decision, known: dict[int, PolicyDocument]) -> Version:
    result: Any = decision.result
    unheld = result.get(UNHELD) if isinstance(result, dict) else None
    return Version(
        decision_id=decision.id,
        version=decision.declaration_version,
        decided_at=decision.decided_at,
        channel=decision.channel,
        control_type=decision.control_type,
        policy=known[decision.policy_version],
        unheld_control_type=unheld.get("control_type") if isinstance(unheld, dict) else None,
        held=isinstance(result, dict) and result.get(STANDING) is not None,
    )


def versions(decisions: Iterable[Decision], known: dict[int, PolicyDocument]) -> list[Version]:
    return [_version(decision, known) for decision in decisions]


def newest_version(session: Session, declaration_id: str) -> int | None:
    statement = query(func.max(Decision.declaration_version)).where(
        Decision.declaration_id == declaration_id
    )
    newest: int | None = session.execute(statement).scalar()
    return newest
