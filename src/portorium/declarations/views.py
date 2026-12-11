"""What the API returns about declarations.

A declaration is read as the decisions taken on its versions, each in the view its caller may see
(``decisions.views``), with what an inspection of it follows and where that inspection stands.

An officer gets no field that records the random draw (ADR 0013): the officer view of each version
and the officer view an inspection would show hold no baseline, basis, draw, rate, segment, seed
or reason's recommendation, and a list holds no reason or count of reasons. That labels no random
check; it does not hide every one. An attentive officer can still infer some, as ADR 0013 and
ADR 0015 accept: a controlled declaration with no reason, an outcome stricter than its reasons,
and a reported declaration that an amendment with no reason of its own brings back to wait (its
inspection status says ``waiting``, not ``signed``). Nothing to choose from, "start next" oldest
first, and the random-check monitor are what limit and measure that.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from portorium.decisions.ranks import ChannelRank
from portorium.decisions.views import DecisionView, ViewKind
from portorium.inspections.controlling import InspectionStatus
from portorium.inspections.instructing import Instruction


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
    declaration_version: int | None
    """The version the inspection being drafted is on, or else the one its latest report
    inspected; ``null`` when it has neither."""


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
    """What an inspection of the declaration follows (``inspections.instructing.followed``), as
    an inspection shows it, whoever reads it; ``null`` for a caller who may see only outcomes
    (``decisions:read`` alone)."""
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
