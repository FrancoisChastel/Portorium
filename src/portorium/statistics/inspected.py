"""Read each declaration's first report for the random-check quality monitor.

The first report (revision 1) is the inspection as it was performed: a revision corrects it
later, and a newer controlled version is a new inspection. For each first report signed in the
period (``since`` to ``as_of``) this reads its office and signer, its result, how it was opened,
its active time, its checklist ticks and the finding fields left for the risk office, from the
report row and four paths of its frozen inputs; the opening time from its inspection; whether the
declaration was a random check at the version inspected (a member of the control group whose
first selected version is that one or an earlier one); and when its first version with a control
outcome was decided, for the time waited.

Reads only; the comparison is ``quality.quality``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.orm import Session

from portorium.errors import ReportUnreadable
from portorium.index.orm import DecisionFact
from portorium.inspections.controlling import NO_CONTROL
from portorium.inspections.lists import policies
from portorium.inspections.orm import Inspection
from portorium.reports.orm import InspectionReport
from portorium.statistics.quality import Inspected
from portorium.statistics.queries import members
from portorium.statistics.units import Member

CAPTURED = frozenset({"compliant", "irregularity"})
DIRECT = "direct"


class _Read(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)


class _Tick(_Read):
    ticked: bool


class _Finding(_Read):
    left_for_risk_office: list[str]


def _first_reports(as_of: datetime, since: datetime | None) -> ColumnElement[bool]:
    report = InspectionReport
    condition = (report.revision == 1) & (report.signed_at <= as_of)
    return condition if since is None else condition & (report.signed_at >= since)


def _first_controlled(
    session: Session, as_of: datetime, since: datetime | None
) -> dict[str, datetime]:
    """When each reported declaration's first version with a control outcome was decided."""
    defaults = {version: policy.control_types[0] for version, policy in policies(session).items()}
    reported = select(InspectionReport.declaration_id).where(_first_reports(as_of, since))
    facts = session.execute(
        select(
            DecisionFact.declaration_id,
            DecisionFact.decided_at,
            DecisionFact.control_type,
            DecisionFact.policy_version,
        ).where(DecisionFact.decided_at <= as_of, DecisionFact.declaration_id.in_(reported))
    )
    first: dict[str, datetime] = {}
    for declaration_id, decided_at, control_type, policy_version in facts:
        if control_type in (NO_CONTROL, defaults.get(policy_version)):
            continue
        if declaration_id not in first or decided_at < first[declaration_id]:
            first[declaration_id] = decided_at
    return first


def _read(report_id: str, checklist: Any, findings: Any) -> tuple[list[_Tick], list[_Finding]]:
    try:
        if not isinstance(checklist, list) or not isinstance(findings, list):
            raise TypeError
        return [_Tick.model_validate(item) for item in checklist], [
            _Finding.model_validate(item) for item in findings
        ]
    except (TypeError, ValidationError):
        raise ReportUnreadable(
            "A report's checklist or findings cannot be read. An operator has to examine it.",
            details={"report_id": report_id},
        ) from None


def _waited(opened_at: datetime, controlled_at: datetime | None) -> float | None:
    if controlled_at is None or controlled_at > opened_at:
        return None
    return (opened_at - controlled_at).total_seconds()


def _statement(as_of: datetime, since: datetime | None) -> Select[Any]:
    report, frozen = InspectionReport, InspectionReport.frozen_inputs
    return (
        select(
            report.id,
            report.declaration_id,
            report.declaration_version,
            report.office,
            report.signed_by,
            report.result,
            Inspection.opened_at,
            frozen[("opening", "via")].as_string(),
            frozen[("times", "active_seconds")].as_integer(),
            frozen[("draft", "checklist")],
            frozen[("draft", "findings")],
        )
        .join(Inspection, Inspection.id == report.inspection_id)
        .where(_first_reports(as_of, since))
    )


def _inspected(row: Any, drawn: dict[str, Member], controlled: dict[str, datetime]) -> Inspected:
    report_id, declaration_id, version, office, officer, result, opened_at = row[:7]
    via, active, checklist, findings = row[7:]
    ticks, found = _read(report_id, checklist, findings)
    if active is None:
        raise ReportUnreadable(
            "A report's active time cannot be read. An operator has to examine it.",
            details={"report_id": report_id},
        )
    member = drawn.get(declaration_id)
    return Inspected(
        office=office,
        officer=officer,
        random=member is not None and member.version <= version,
        waiting_seconds=_waited(opened_at, controlled.get(declaration_id)),
        active_seconds=float(active),
        complete=all(tick.ticked for tick in ticks)
        and not any(item.left_for_risk_office for item in found),
        checklist_share=sum(tick.ticked for tick in ticks) / len(ticks) if ticks else None,
        captured=result in CAPTURED,
        direct=via == DIRECT,
    )


def first_reports(session: Session, as_of: datetime, since: datetime | None) -> list[Inspected]:
    """Every first report signed from ``since`` (the beginning when ``None``) to ``as_of``."""
    rows: Sequence[Any] = session.execute(_statement(as_of, since)).all()
    drawn, controlled = members(session, as_of), _first_controlled(session, as_of, since)
    return [_inspected(row, drawn, controlled) for row in rows]
