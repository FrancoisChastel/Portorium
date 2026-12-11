"""The queries behind reading and searching declarations.

A declaration is stored as the decisions on its versions. A search matches the start of the
identifier in any case; on PostgreSQL an index on ``lower(declaration_id)`` serves it (migration
0009). The office is the latest version's, read from its snapshot as the waiting list reads it.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.inspections.lists import office_column
from portorium.inspections.orm import Inspection
from portorium.reports.orm import InspectionReport

_ESCAPE = "\\"
"""Not a character an identifier may hold, so a prefix needs only its wildcards escaped."""


@dataclass(frozen=True, slots=True)
class Search:
    prefix: str
    office: str | None
    importer: str | None
    limit: int
    offset: int


def identifier_starts_with(prefix: str) -> ColumnElement[bool]:
    """The decision's declaration identifier starts with ``prefix``, in any case. The pattern is
    the prefix with its wildcards escaped and ``%`` after it, which PostgreSQL serves from the
    index on ``lower(declaration_id)`` when it plans with the value (migration 0009). Identifiers
    are ASCII, so Python's lower case and the database's agree."""
    escaped = prefix.lower().replace("%", f"{_ESCAPE}%").replace("_", f"{_ESCAPE}_")
    return func.lower(Decision.declaration_id).like(f"{escaped}%", escape=_ESCAPE)


def search(session: Session, asked: Search) -> tuple[list[Decision], int]:
    """For each declaration whose identifier starts with the prefix, the decision of its latest
    version, by identifier; and how many there are."""
    newest = (
        select(Decision.declaration_id, func.max(Decision.declaration_version).label("version"))
        .where(identifier_starts_with(asked.prefix))
        .group_by(Decision.declaration_id)
        .subquery("newest")
    )
    statement = select(Decision).join(
        newest,
        and_(
            Decision.declaration_id == newest.c.declaration_id,
            Decision.declaration_version == newest.c.version,
        ),
    )
    if asked.office is not None:
        statement = statement.where(office_column(session) == asked.office)
    if asked.importer is not None:
        importer = Decision.declaration[("importer", "id")].as_string()
        statement = statement.where(importer == asked.importer)
    counted = select(func.count()).select_from(statement.subquery())
    total = int(session.execute(counted).scalar_one())
    page = statement.order_by(Decision.declaration_id).limit(asked.limit).offset(asked.offset)
    return list(session.execute(page).scalars()), total


def drafts_of(session: Session, declaration_ids: Collection[str]) -> dict[str, Inspection]:
    """The inspection being drafted of each declaration that has one."""
    if not declaration_ids:
        return {}
    rows = session.execute(
        select(Inspection).where(
            Inspection.declaration_id.in_(declaration_ids), Inspection.status != "signed"
        )
    ).scalars()
    return {row.declaration_id: row for row in rows}


def reported_versions(session: Session, declaration_ids: Collection[str]) -> dict[str, int]:
    """The highest version a report of each declaration inspected, for those that have one."""
    if not declaration_ids:
        return {}
    rows = session.execute(
        select(InspectionReport.declaration_id, func.max(InspectionReport.declaration_version))
        .where(InspectionReport.declaration_id.in_(declaration_ids))
        .group_by(InspectionReport.declaration_id)
    ).all()
    return {declaration_id: int(version) for declaration_id, version in rows}
