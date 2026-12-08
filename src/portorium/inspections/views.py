"""What the API returns about inspections.

An inspection embeds the officer view of its decision, never the full one, whoever reads it:
the reasons and the instruction, never the baseline, the basis, the random draw or a reason's
recommendation (ADR 0013). A token delegated to an assistant reads inspections with the owner and
the writer of each event withheld.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from portorium.decisions.service import DecisionInstruction
from portorium.inspections.checks import Problem
from portorium.inspections.state import (
    ChecklistTick,
    Correction,
    Details,
    Dropped,
    Finding,
    InspectionState,
    Pending,
    Proposal,
    ReasonCheck,
    Status,
    TimeNote,
)


class DraftOut(BaseModel):
    """The content of the draft: the fold of its events."""

    corrections: list[Correction]
    findings: list[Finding]
    proposals: list[Proposal]
    """Automatic findings, as proposed by signal providers and decided by the officer."""
    dropped: list[Dropped]
    reason_checks: list[ReasonCheck]
    checklist: list[ChecklistTick]
    details: Details
    pending: Pending | None
    time_notes: list[TimeNote]


class InspectionOut(BaseModel):
    id: str
    decision_id: str
    declaration_id: str
    declaration_version: int
    office: str
    status: Status
    owner: str | None
    """Withheld from a delegated token."""
    opened_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    taxonomy_version: int
    settings_version: int
    policy_version: int
    sequence: int
    """The number of the last event: what the next write must say it has seen."""
    hash: str
    active_seconds: int
    decision: DecisionInstruction
    draft: DraftOut
    problems: list[Problem]
    blockers: list[Problem]
    """The problems that stand in the way of signing."""


class EventOut(BaseModel):
    sequence: int
    kind: str
    payload: dict[str, Any]
    actor: str | None
    """Withheld from a delegated token."""
    at: datetime
    previous_hash: str
    hash: str


class InspectionSummary(BaseModel):
    id: str
    status: str
    owner: str | None
    opened_at: datetime
    updated_at: datetime
    sequence: int


class WorkItem(BaseModel):
    """A decision to inspect, with its inspection if it has one. No reasons, and no count of
    them: nothing in a list tells one declaration to inspect from another (ADR 0013)."""

    decision_id: str
    declaration_id: str
    declaration_version: int
    office: str
    decided_at: datetime
    channel: str
    control_type: str
    inspection: InspectionSummary | None


_DRAFT_FIELDS = set(DraftOut.model_fields)


def draft_of(state: InspectionState) -> DraftOut:
    return DraftOut.model_validate(
        {name: getattr(state, name) for name in _DRAFT_FIELDS}, from_attributes=True
    )
