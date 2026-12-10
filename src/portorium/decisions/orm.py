from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from portorium.db import Base, JSONType, UTCDateTime

_CONTROLLED = text("control_type <> 'none'")
"""Decisions that may call for an inspection, for the waiting list (migration 0005)."""


class Decision(Base):
    """A decision and everything needed to recompute it.

    The unique constraint makes one decision per declaration version a
    property of the database, whatever two concurrent requests do.
    """

    __tablename__ = "decisions"
    __table_args__ = (
        UniqueConstraint(
            "declaration_id", "declaration_version", name="uq_decisions_declaration_version"
        ),
        Index(
            "ix_decisions_controlled",
            "decided_at",
            postgresql_where=_CONTROLLED,
            sqlite_where=_CONTROLLED,
        ),
        Index(
            "ix_decisions_controlled_office",
            text("(declaration ->> 'office')"),
            "decided_at",
            postgresql_where=_CONTROLLED,
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    declaration_id: Mapped[str] = mapped_column(String(64))
    declaration_version: Mapped[int] = mapped_column(Integer)
    declaration: Mapped[dict[str, Any]] = mapped_column(JSONType)
    policy_version: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(32))
    control_type: Mapped[str] = mapped_column(String(32))
    baseline_channel: Mapped[str] = mapped_column(String(32))
    baseline_control_type: Mapped[str] = mapped_column(String(32))
    unheld_control_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """The control type before the standing held it, as ``result.unheld`` has it; ``None``
    without a standing (ADR 0015, migration 0008). The waiting list reads it."""
    result: Mapped[dict[str, Any]] = mapped_column(JSONType)
    evaluated_rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONType)
    plugin_calls: Mapped[list[dict[str, Any]]] = mapped_column(JSONType)
    seed_id: Mapped[str] = mapped_column(String(64))
    engine_version: Mapped[str] = mapped_column(String(32))
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime)
    requested_by: Mapped[str] = mapped_column(String(256))
