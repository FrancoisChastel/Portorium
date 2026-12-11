"""What the API returns about inspections.

An inspection embeds the officer view of its decision, never the full one, whoever reads it:
the reasons and the instruction, never the baseline, the basis, the random draw or a reason's
recommendation (ADR 0013). A token delegated to an assistant reads inspections with the owner and
the writer of each event withheld.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from portorium.decisions.orm import Decision
from portorium.decisions.ranks import ChannelRank, channel_rank
from portorium.inspections import controlling
from portorium.inspections.checks import Problem
from portorium.inspections.controlling import Version
from portorium.inspections.instructing import Instruction
from portorium.inspections.state import (
    ChecklistTick,
    Correction,
    DeclaredOutcome,
    Details,
    Dropped,
    Finding,
    InspectionState,
    Opening,
    Pending,
    Proposal,
    ReasonCheck,
    Revises,
    Status,
    Suggestion,
    TimeNote,
)


class DraftOut(BaseModel):
    """The content of the draft: the fold of its events."""

    corrections: list[Correction]
    findings: list[Finding]
    proposals: list[Proposal]
    """Automatic findings, as proposed by signal providers and decided by the officer."""
    dropped: list[Dropped]
    suggestions: list[Suggestion]
    """Every exchange with the text-to-finding plugin, with the candidates it offered."""
    reason_checks: list[ReasonCheck]
    checklist: list[ChecklistTick]
    details: Details
    outcome: DeclaredOutcome | None
    """A result the officer chose; ``null`` while the findings give it."""
    pending: Pending | None
    time_notes: list[TimeNote]


class InspectionOut(BaseModel):
    id: str
    decision_id: str
    """The version of the declaration the inspection is on: its latest when it opened."""
    controlling_decision_id: str
    """The decision whose instruction it follows: the strictest outcome among the versions."""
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
    revision: int
    """1 for the first draft; a revision corrects the signed report it ``revises``."""
    revises: Revises | None
    report_id: str | None
    """The report it was signed into, once signed."""
    active_seconds: int
    opening: Opening
    decision: Instruction
    """The officer view of the controlling decision, with the reasons of every version up to the
    one the inspection is on, each saying the version it came from."""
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
    """A declaration to inspect, with its inspection if it has one. No reasons, and no count of
    them: nothing in a list tells one declaration to inspect from another (ADR 0013)."""

    declaration_id: str
    declaration_version: int
    """The latest version decided, or the one the inspection is on."""
    decision_id: str
    """That version's decision."""
    office: str
    decided_at: datetime
    waiting_since: datetime | None
    """When its first version with a control outcome was decided; for a declaration waiting
    again, its first one after the version its last report inspected."""
    channel: str
    control_type: str
    """The strictest outcome among its versions, or the one the inspection follows."""
    channel_rank: ChannelRank | None
    """Where that channel stands in the policy it was decided under, for its colour."""
    inspection: InspectionSummary | None


def work_item(
    rows: Sequence[Decision],
    on: str | None = None,
    follows: str | None = None,
    inspection: InspectionSummary | None = None,
    *,
    versions: Sequence[Version],
    waiting_since: datetime | None = None,
) -> WorkItem:
    """The item of a declaration, from its decisions. An inspection names the decision it is on
    (``on``) and the one it follows (``follows``); otherwise they are the latest and the
    strictest. A declaration waiting again after a report waits since ``waiting_since``."""
    by_id = {row.id: row for row in rows}
    latest = by_id[on or controlling.latest(versions).decision_id]
    strictest = by_id[follows or controlling.controlling(versions).decision_id]
    policy = next(version.policy for version in versions if version.decision_id == strictest.id)
    first = controlling.first_controlled(versions)
    since = waiting_since or (None if first is None else first.decided_at)
    return WorkItem(
        declaration_id=latest.declaration_id,
        declaration_version=latest.declaration_version,
        decision_id=latest.id,
        office=str(latest.declaration.get("office", "")),
        decided_at=latest.decided_at,
        waiting_since=since,
        channel=strictest.channel,
        control_type=strictest.control_type,
        channel_rank=channel_rank(strictest.channel, policy),
        inspection=inspection,
    )


_DRAFT_FIELDS = set(DraftOut.model_fields)


def draft_of(state: InspectionState) -> DraftOut:
    return DraftOut.model_validate(
        {name: getattr(state, name) for name in _DRAFT_FIELDS}, from_attributes=True
    )
