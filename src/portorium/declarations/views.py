"""What the API returns about declarations.

A declaration is read as the decisions taken on its versions, each in the view its caller may see
(``decisions.views``), with what an inspection of it follows and where that inspection stands. An
officer is told nothing that depends on the random draw (ADR 0013): the officer view of each
version, the officer view an inspection would show, and no reason or count of reasons in a list.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from portorium.decisions.ranks import ChannelRank
from portorium.decisions.service import DecisionInstruction
from portorium.decisions.views import DecisionView, ViewKind
from portorium.inspections.controlling import InspectionStatus


class Instruction(DecisionInstruction):
    """What an inspection of the declaration follows (``inspections.instructing.followed``): the
    outcome of its controlling decision, with the reasons of every version and the standing
    last, as an officer is shown it, whoever reads it."""

    channel_rank: ChannelRank | None


class DeclarationVersion(BaseModel):
    version: int
    decided_at: datetime
    channel_rank: ChannelRank | None
    """Where this version's channel stands in the policy it was decided under."""
    decision: DecisionView
    """In the view the caller may see; ``view`` on the declaration says which."""


class DeclarationInspection(BaseModel):
    status: InspectionStatus
    waiting_since: datetime | None
    """While it waits: since its first controlled version no report covers."""
    inspection_id: str | None
    """The inspection being drafted, while there is one."""
    owner: str | None
    """Who drafts it; withheld from a token delegated to an assistant."""
    report_id: str | None
    """The latest revision of its signed report, if it has one."""


class DeclarationOut(BaseModel):
    declaration_id: str
    office: str
    """Where the latest version was lodged."""
    latest_version: int
    view: ViewKind
    """Which view of a decision the caller gets: ``officer``, ``full`` or ``summary``."""
    declaration: dict[str, Any]
    """The latest decided version, as it was stored."""
    instruction: Instruction | None
    """``null`` for a caller who may see only outcomes (``decisions:read`` alone)."""
    versions: list[DeclarationVersion]
    """Every decided version, newest first."""
    inspection: DeclarationInspection | None
    """``null`` for a caller who may not read inspections (``outcomes:read``)."""


class DeclarationSummary(BaseModel):
    """A declaration found by a search: no reasons and no count of them."""

    declaration_id: str
    latest_version: int
    decided_at: datetime
    """When its latest version was decided."""
    office: str
    channel: str
    control_type: str
    """The outcome an inspection of it follows, as in the waiting list."""
    channel_rank: ChannelRank | None
    inspection_status: InspectionStatus | None
    """``null`` for a caller who may not read inspections (``outcomes:read``)."""
