"""The latest report of each declaration as of a time.

A declaration's reports are its revisions, signed in order, so as of ``as_of`` its latest report
is the highest revision signed by then. Statistics use it two ways:

- ``inspected_versions`` is the decision index's ``InspectedVersions`` seam: for each declaration
  with a report signed by ``as_of``, the version its latest report inspected and its result. One
  row per declaration. The control group decides which of them are its outcome: a report on a
  declaration that is not in the group adds nothing, and one not performed, or of a version
  earlier than the one drawn, is non-response;
- ``intelligence`` lists the intelligence signals of those latest reports, for analysts: a signal
  a revision removed is no longer listed once the revision is signed.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ColumnElement, Select, exists, func, select
from sqlalchemy.orm import Session, aliased

from portorium.reports.orm import InspectionReport

_Later = aliased(InspectionReport, name="later")


def _latest(as_of: datetime) -> ColumnElement[bool]:
    """The report is signed by ``as_of`` and no later revision of its declaration is."""
    report = InspectionReport
    later = exists().where(
        _Later.declaration_id == report.declaration_id,
        _Later.revision > report.revision,
        _Later.signed_at <= as_of,
    )
    return (report.signed_at <= as_of) & ~later


def inspected_versions(as_of: datetime) -> Select[str, int, str]:
    """``(declaration_id, declaration_version, result)`` of each declaration's latest report by
    ``as_of``: the version it inspected and its result."""
    report = InspectionReport
    return select(report.declaration_id, report.declaration_version, report.result).where(
        _latest(as_of)
    )


def intelligence(
    session: Session, as_of: datetime, office: str | None, limit: int, offset: int
) -> tuple[list[InspectionReport], int]:
    """The latest reports by ``as_of`` that carry an intelligence signal, oldest signed first."""
    statement = select(InspectionReport).where(
        _latest(as_of), InspectionReport.intelligence_category.is_not(None)
    )
    if office is not None:
        statement = statement.where(InspectionReport.office == office)
    counted = select(func.count()).select_from(statement.subquery())
    total = int(session.execute(counted).scalar_one())
    page = statement.order_by(InspectionReport.signed_at, InspectionReport.id)
    rows = session.execute(page.limit(limit).offset(offset)).scalars()
    return list(rows), total
