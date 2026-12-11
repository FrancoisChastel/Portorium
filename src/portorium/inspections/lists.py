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
list of an office (migration 0005). A version's own outcome is read from the column
``unheld_control_type`` (migration 0008), never from its result.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Literal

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
    union_all,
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
_DECIDED_UNDER = ("active", "superseded")
Earlier = aliased(Decision, name="earlier")
Later = aliased(Decision, name="later")
Held = aliased(Decision, name="held")


def policies(session: Session) -> dict[int, PolicyDocument]:
    """Every policy version a decision can have been taken under."""
    rows = session.execute(
        query(PolicyVersion).where(PolicyVersion.status.in_(_DECIDED_UNDER))
    ).scalars()
    return {row.version: document_of(row) for row in rows}


def _own_control(entity: type[Decision], controls: list[str]) -> ColumnElement[bool]:
    """The control type before a standing held the decision is one of ``controls``; a decision no
    standing held (every one stored before ADR 0015) has none apart from its outcome's. Written
    on the column rather than as a ``coalesce``, so PostgreSQL estimates it from the column's
    statistics, almost all null, and keeps the plans the list had."""
    held = entity.unheld_control_type
    return or_(held.is_(None), held.in_(controls))


def _controlled(entity: type[Decision], known: dict[int, PolicyDocument]) -> ColumnElement[bool]:
    """Decisions whose control type calls for an inspection under their own policy version, and
    whose control type before a standing held them did too (``controlling.controlled``).
    ``control_type <> 'none'`` is stated literally, so the partial indexes apply."""
    clauses = [
        and_(
            entity.policy_version == version,
            entity.control_type.in_(controls),
            _own_control(entity, controls),
        )
        for version, document in known.items()
        if (controls := [code for code in document.control_types[1:] if code != NO_CONTROL])
    ]
    return and_(entity.control_type != NO_CONTROL, or_(*clauses) if clauses else false())


def office_column(
    session: Session, entity: type[Decision] = Decision, name: str = "decisions"
) -> ColumnElement[str]:
    """The office ``entity`` was lodged at, written as the PostgreSQL indexes on it are; ``name``
    is the name the query gives the table (``decisions``, or an alias's)."""
    if session.get_bind().dialect.name == "postgresql":
        return literal_column(f"({name}.declaration ->> 'office')")
    office: ColumnElement[str] = entity.declaration["office"].as_string()
    return office


def _latest(entity: type[Decision]) -> ColumnElement[bool]:
    """``entity`` is its declaration's latest decided version."""
    return ~exists().where(
        Later.declaration_id == entity.declaration_id,
        Later.declaration_version > entity.declaration_version,
    )


def _moved_to(session: Session, office: str, at: bool) -> ColumnElement[bool]:
    """A later version than the waiting one is the latest, and was lodged at ``office``
    (``at``) or at another office (not ``at``).

    A version decided after a controlled one is held at its standing (ADR 0015), so it has an
    ``unheld_control_type``: the partial index on held versions' offices (migration 0009) finds
    such a version without reading the office's history."""
    where = office_column(session, Held, "held")
    return exists().where(
        Held.declaration_id == Decision.declaration_id,
        Held.declaration_version > Decision.declaration_version,
        Held.unheld_control_type.is_not(None),
        _latest(Held),
        where == office if at else where != office,
    )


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


def _waits(known: dict[int, PolicyDocument]) -> list[ColumnElement[bool]]:
    """The decision is its declaration's first controlled version no report covers, and the
    declaration has no inspection being drafted."""
    earlier_waiting = exists().where(
        Earlier.declaration_id == Decision.declaration_id,
        Earlier.declaration_version < Decision.declaration_version,
        _controlled(Earlier, known),
        ~_reported(Earlier.declaration_id, Earlier.declaration_version),
    )
    return [
        _controlled(Decision, known),
        ~_reported(Decision.declaration_id, Decision.declaration_version),
        ~earlier_waiting,
        ~_drafted(Decision.declaration_id),
    ]


def _waiting(
    session: Session,
    known: dict[int, PolicyDocument],
    office: str | None,
    passed: Collection[str] = (),
) -> Select[Decision]:
    """For each waiting declaration, its first controlled version no report covers, oldest
    first; at ``office``, those whose latest version was lodged there.

    A declaration is where its latest version was lodged. Almost always that is where the
    version it waits since was lodged, which the office index serves; a declaration amended to
    another office is left out there and found at its new office from its held latest version.
    The two parts never overlap. Declarations in ``passed`` are left out."""
    waits = _waits(known)
    if passed:
        waits.append(Decision.declaration_id.not_in(passed))
    if office is None:
        return query(Decision).where(*waits).order_by(Decision.decided_at, Decision.declaration_id)
    stayed = query(Decision).where(
        *waits, office_column(session) == office, ~_moved_to(session, office, at=False)
    )
    moved_in = query(Decision).where(
        *waits, office_column(session) != office, _moved_to(session, office, at=True)
    )
    here = aliased(Decision, union_all(stayed, moved_in).subquery("waiting"))
    return query(here).order_by(here.decided_at, here.declaration_id)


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
    session: Session,
    status: str,
    office: str | None,
    limit: int,
    offset: int,
    owner: str | None = None,
) -> tuple[list[Inspection], int]:
    """Inspections in ``status``, oldest opened first; only ``owner``'s when given."""
    statement = (
        query(Inspection)
        .where(Inspection.status == status)
        .order_by(Inspection.opened_at, Inspection.id)
    )
    if office is not None:
        statement = statement.where(Inspection.office == office)
    if owner is not None:
        statement = statement.where(Inspection.owner == owner)
    page = session.execute(statement.limit(limit).offset(offset)).scalars()
    return list(page), _count(session, statement)


def oldest_waiting(
    session: Session, office: str | None, passed: Collection[str]
) -> Decision | None:
    """The first controlled version of the oldest waiting declaration not in ``passed``."""
    statement = _waiting(session, policies(session), office, passed)
    found: Decision | None = session.execute(statement.limit(1)).scalars().first()
    return found


def lock_waiting(session: Session, waiting: Decision) -> bool:
    """Lock the row a declaration waits since (``FOR NO KEY UPDATE``), unless another request
    holds it. On PostgreSQL a row another request has locked is skipped (``SKIP LOCKED``), so two
    officers starting at once never get the same declaration; SQLite has a single writer and
    ignores the lock."""
    statement = (
        query(Decision.id)
        .where(Decision.id == waiting.id)
        .with_for_update(key_share=True, skip_locked=True)
    )
    return session.execute(statement).scalar_one_or_none() is not None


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
    return Version(
        decision_id=decision.id,
        version=decision.declaration_version,
        decided_at=decision.decided_at,
        channel=decision.channel,
        control_type=decision.control_type,
        policy=known[decision.policy_version],
        unheld_control_type=decision.unheld_control_type,
        held=decision.unheld_control_type is not None,
    )


def versions(decisions: Iterable[Decision], known: dict[int, PolicyDocument]) -> list[Version]:
    return [_version(decision, known) for decision in decisions]


def newest_version(session: Session, declaration_id: str) -> int | None:
    statement = query(func.max(Decision.declaration_version)).where(
        Decision.declaration_id == declaration_id
    )
    newest: int | None = session.execute(statement).scalar()
    return newest
