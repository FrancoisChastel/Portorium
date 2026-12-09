"""Read each declaration's first report for the random-check quality monitor.

The first report (revision 1) is the inspection as it was performed: a revision corrects it
later, and a newer controlled version is a new inspection. For each first report signed in a
period (from ``start``, until ``end``) this reads its office and signer, its result, the control
performed, how it was opened, its active time, its checklist ticks and the finding fields left for
the risk office, from the report row and paths of its frozen inputs (``reports.paths``); the
opening time from its inspection; and from the decision index, whether it was a random check or a
targeted one, and when its first version with a control outcome was decided, for the time waited.

**Random or targeted** follows the controlling decision's draw and baseline (its outcome before
the random raise). It is a targeted inspection when its baseline was already a control (a control
type other than the default and ``none``), drawn or not: the officer was given reasons. It is a
random check when that decision was selected and its baseline was not a control, whatever its
channel: nothing but the draw sent it to a control, even if a rule on the default outcome, or one
that routes to another channel with no control, hit it. Random checks are thus the unflagged part
of the set the base rates rest on: a drawn declaration whose baseline was already a control is in
the base rates but counted here as targeted. Any other first report (a declaration opened with no
control outcome) is left out.

Reads only; the comparison is ``quality.quality``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import ColumnElement, Select, select
from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.index.orm import DecisionFact
from portorium.inspections.controlling import NO_CONTROL
from portorium.inspections.lists import policies
from portorium.inspections.orm import Inspection
from portorium.reports import paths
from portorium.reports.orm import InspectionReport
from portorium.statistics.quality import RANDOM, TARGETED, Inspected, Kind
from portorium.statistics.queries import check_builder, unreadable

CAPTURED = frozenset({"compliant", "irregularity"})
DIRECT = "direct"


class _Read(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore", strict=True)


class _Tick(_Read):
    ticked: bool


class _Finding(_Read):
    left_for_risk_office: list[str]


def _first_reports(start: datetime, end: datetime) -> ColumnElement[bool]:
    report = InspectionReport
    return (report.revision == 1) & (report.signed_at >= start) & (report.signed_at < end)


def _first_controlled(session: Session, start: datetime, end: datetime) -> dict[str, datetime]:
    """When each reported declaration's first version with a control outcome was decided."""
    defaults = {version: policy.control_types[0] for version, policy in policies(session).items()}
    reported = select(InspectionReport.declaration_id).where(_first_reports(start, end))
    facts = session.execute(
        select(
            DecisionFact.declaration_id,
            DecisionFact.decided_at,
            DecisionFact.control_type,
            DecisionFact.policy_version,
        ).where(DecisionFact.decided_at < end, DecisionFact.declaration_id.in_(reported))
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
        raise unreadable(report_id, "checklist or findings") from None


def _waited(opened_at: datetime, controlled_at: datetime | None) -> float | None:
    if controlled_at is None or controlled_at > opened_at:
        return None
    return (opened_at - controlled_at).total_seconds()


def _kind(selected: bool, baseline: tuple[str, str], policy: PolicyDocument | None) -> Kind | None:
    if policy is None:
        return None
    if baseline[1] not in (policy.default_outcome.control_type, NO_CONTROL):
        return TARGETED
    return RANDOM if selected else None


def _statement(start: datetime, end: datetime) -> Select[*tuple[Any, ...]]:
    report, frozen = InspectionReport, InspectionReport.frozen_inputs
    return (
        select(
            report.id,
            report.report_builder_version,
            report.declaration_id,
            report.office,
            report.signed_by,
            report.result,
            Inspection.opened_at,
            DecisionFact.selected,
            DecisionFact.baseline_channel,
            DecisionFact.baseline_control_type,
            DecisionFact.policy_version,
            frozen[paths.CONTROL_PERFORMED].as_string(),
            frozen[paths.OPENING_VIA].as_string(),
            frozen[paths.ACTIVE_SECONDS].as_integer(),
            frozen[paths.CHECKLIST],
            frozen[paths.FINDINGS],
        )
        .join(Inspection, Inspection.id == report.inspection_id)
        .join(DecisionFact, DecisionFact.decision_id == report.controlling_decision_id)
        .where(_first_reports(start, end))
    )


def _inspected(
    row: Any, controlled: dict[str, datetime], known: Mapping[int, PolicyDocument]
) -> Inspected | None:
    report_id, builder, declaration_id, office, officer, result, opened_at = row[:7]
    selected, baseline_channel, baseline_control, policy_version = row[7:11]
    performed, via, active, checklist, findings = row[11:]
    check_builder(report_id, builder)
    kind = _kind(selected, (baseline_channel, baseline_control), known.get(policy_version))
    if kind is None:
        return None
    ticks, found = _read(report_id, checklist, findings)
    if active is None or performed is None:
        raise unreadable(report_id, "control or active time")
    return Inspected(
        office=office,
        officer=officer,
        kind=kind,
        control_type=performed,
        waiting_seconds=_waited(opened_at, controlled.get(declaration_id)),
        active_seconds=float(active),
        complete=all(tick.ticked for tick in ticks)
        and not any(item.left_for_risk_office for item in found),
        checklist_share=sum(tick.ticked for tick in ticks) / len(ticks) if ticks else None,
        captured=result in CAPTURED,
        direct=via == DIRECT,
    )


def first_reports(session: Session, start: datetime, end: datetime) -> list[Inspected]:
    """Every first report signed from ``start`` until ``end``, random or targeted."""
    rows: Sequence[Any] = session.execute(_statement(start, end)).all()
    controlled = _first_controlled(session, start, end)
    known = policies(session)
    found = (_inspected(row, controlled, known) for row in rows)
    return [item for item in found if item is not None]
