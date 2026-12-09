"""Read each declaration's first report for the random-check quality monitor.

The first report (revision 1) is the inspection as it was performed: a revision corrects it
later, and a newer controlled version is a new inspection. For each first report signed in a
period (from ``start``, until ``end``) this reads its office and signer, its result, the control
performed, how it was opened, its active time, its checklist ticks and the finding fields left for
the risk office, from the report row and paths of its frozen inputs (``reports.paths``); the
opening time from its inspection; and from the decision index, whether it was a random check or a
targeted one, and when its first version with a control outcome was decided, for the time waited.

**Random or targeted** follows the draws and baselines (outcomes before the random raise) of every
version up to the one inspected, whose reasons the officer was shown (ADR 0015): not only the
decision the inspection follows, which a standing may hold at a lower version's control. It is a
targeted inspection when a version's baseline was a control (a control type other than its
policy's default and ``none``), drawn or not: the officer was given reasons. It is a random check
when a version was selected and none's baseline was a control, whatever its channel: nothing but
the draw sent it to a control, even if a rule on the default outcome, or one that routes to another
channel with no control, hit it. Random checks are thus the unflagged part of the set the base
rates rest on: a drawn declaration whose baseline was already a control is in the base rates but
counted here as targeted. Any other first report (a declaration opened with no control outcome) is
left out. For a declaration with one version, this is that version's draw and baseline.

Reads only; the comparison is ``quality.quality``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class _Decided:
    """A decided version of a reported declaration, as the index holds it."""

    version: int
    decided_at: datetime
    control_type: str
    selected: bool
    baseline_control_type: str
    policy_version: int


def _decided(session: Session, start: datetime, end: datetime) -> dict[str, list[_Decided]]:
    """Every version decided before ``end`` of each declaration with a first report in the
    period."""
    reported = select(InspectionReport.declaration_id).where(_first_reports(start, end))
    facts = session.execute(
        select(
            DecisionFact.declaration_id,
            DecisionFact.declaration_version,
            DecisionFact.decided_at,
            DecisionFact.control_type,
            DecisionFact.selected,
            DecisionFact.baseline_control_type,
            DecisionFact.policy_version,
        ).where(DecisionFact.decided_at < end, DecisionFact.declaration_id.in_(reported))
    )
    found: dict[str, list[_Decided]] = defaultdict(list)
    for declaration_id, version, decided_at, control_type, selected, baseline, policy in facts:
        found[declaration_id].append(
            _Decided(version, decided_at, control_type, selected, baseline, policy)
        )
    return found


def _first_controlled(
    decided: Sequence[_Decided], known: Mapping[int, PolicyDocument]
) -> datetime | None:
    """When the declaration's first version with a control outcome was decided."""
    defaults = {version: policy.control_types[0] for version, policy in known.items()}
    times = [
        item.decided_at
        for item in decided
        if item.control_type not in (NO_CONTROL, defaults.get(item.policy_version))
    ]
    return min(times, default=None)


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


def _kind(
    decided: Sequence[_Decided], inspected: int, known: Mapping[int, PolicyDocument]
) -> Kind | None:
    """Targeted when a version up to the one inspected had a control for baseline; random when
    none did and one was selected."""
    covered = [item for item in decided if item.version <= inspected]
    if not covered or any(item.policy_version not in known for item in covered):
        return None
    if any(
        item.baseline_control_type
        not in (known[item.policy_version].default_outcome.control_type, NO_CONTROL)
        for item in covered
    ):
        return TARGETED
    return RANDOM if any(item.selected for item in covered) else None


def _statement(start: datetime, end: datetime) -> Select[*tuple[Any, ...]]:
    report, frozen = InspectionReport, InspectionReport.frozen_inputs
    return (
        select(
            report.id,
            report.report_builder_version,
            report.declaration_id,
            report.declaration_version,
            report.office,
            report.signed_by,
            report.result,
            Inspection.opened_at,
            frozen[paths.CONTROL_PERFORMED].as_string(),
            frozen[paths.OPENING_VIA].as_string(),
            frozen[paths.ACTIVE_SECONDS].as_integer(),
            frozen[paths.CHECKLIST],
            frozen[paths.FINDINGS],
        )
        .join(Inspection, Inspection.id == report.inspection_id)
        .where(_first_reports(start, end))
    )


def _inspected(
    row: Any, decided: Mapping[str, list[_Decided]], known: Mapping[int, PolicyDocument]
) -> Inspected | None:
    report_id, builder, declaration_id, inspected_version, office, officer, result = row[:7]
    opened_at, performed, via, active, checklist, findings = row[7:]
    check_builder(report_id, builder)
    versions = decided.get(declaration_id, [])
    kind = _kind(versions, inspected_version, known)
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
        waiting_seconds=_waited(opened_at, _first_controlled(versions, known)),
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
    decided = _decided(session, start, end)
    known = policies(session)
    found = (_inspected(row, decided, known) for row in rows)
    return [item for item in found if item is not None]
