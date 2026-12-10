"""Inspections and their events.

An inspection row is the head of a chain of events: what it was opened on, which never changes,
and its current status, owner and last event, which change only when an event is appended. The
events are append-only. On PostgreSQL, triggers enforce both (migration 0005): an inspection is
created open with no event, its head moves only forward and only to an event that exists, a
signed inspection never changes, and events are never changed or removed and always follow the
last one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from portorium.db import Base, JSONType, UTCDateTime

_HASH = 64
_UNSIGNED = text("status <> 'signed'")


class Inspection(Base):
    """An inspection of a declaration, opened on its latest decided version (``decision_id``)
    and guided by the strictest control outcome among its versions (``controlling_decision_id``).
    The partial unique index makes "at most one inspection being drafted per declaration" a
    property of the database, whatever two officers do at the same moment."""

    __tablename__ = "inspections"
    __table_args__ = (
        Index(
            "uq_inspections_declaration_unsigned",
            "declaration_id",
            unique=True,
            postgresql_where=_UNSIGNED,
            sqlite_where=_UNSIGNED,
        ),
        Index("ix_inspections_declaration", "declaration_id", "declaration_version"),
        Index("ix_inspections_status_opened", "status", "opened_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("decisions.id", name="fk_inspections_decision")
    )
    controlling_decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("decisions.id", name="fk_inspections_controlling_decision")
    )
    declaration_id: Mapped[str] = mapped_column(String(64))
    declaration_version: Mapped[int] = mapped_column(Integer)
    office: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24))
    owner: Mapped[str] = mapped_column(String(256))
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    taxonomy_version: Mapped[int] = mapped_column(Integer)
    """Like a decision's policy version, the versions in force are not foreign keys: versions
    are never removed (migrations 0001 to 0003), and the opening event records them too."""
    settings_version: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[int] = mapped_column(Integer)
    last_sequence: Mapped[int] = mapped_column(Integer)
    last_hash: Mapped[str] = mapped_column(String(_HASH))


class InspectionEvent(Base):
    __tablename__ = "inspection_events"

    inspection_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inspections.id", name="fk_inspection_events_inspection"),
        primary_key=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType)
    actor: Mapped[str] = mapped_column(String(256))
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    previous_hash: Mapped[str] = mapped_column(String(_HASH))
    hash: Mapped[str] = mapped_column(String(_HASH))
