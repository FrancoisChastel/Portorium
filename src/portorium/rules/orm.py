from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from portorium.db import Base, JSONType, UTCDateTime

_LIVE = text("status IN ('active', 'paused')")
_OPEN = text("status IN ('draft', 'in_review')")


class RuleVersion(Base):
    """One version of a rule. Content is frozen once the version leaves ``draft``.

    The partial unique indexes make the database itself refuse a second
    published version, or a second version under review, for the same rule,
    even when two requests race past the service's checks.
    """

    __tablename__ = "rule_versions"
    __table_args__ = (
        CheckConstraint("mandatory OR valid_until IS NOT NULL", name="ck_rule_versions_expiry"),
        Index("ix_rule_versions_status", "status"),
        Index(
            "uq_rule_versions_live",
            "rule_id",
            unique=True,
            postgresql_where=_LIVE,
            sqlite_where=_LIVE,
        ),
        Index(
            "uq_rule_versions_open",
            "rule_id",
            unique=True,
            postgresql_where=_OPEN,
            sqlite_where=_OPEN,
        ),
    )

    rule_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    title: Mapped[str] = mapped_column(String(200))
    hypothesis: Mapped[str] = mapped_column(Text)
    expression: Mapped[dict[str, Any]] = mapped_column(JSONType)
    channel: Mapped[str] = mapped_column(String(32))
    control_type: Mapped[str] = mapped_column(String(32))
    mandatory: Mapped[bool] = mapped_column(Boolean)
    valid_from: Mapped[datetime] = mapped_column(UTCDateTime)
    valid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    scope_offices: Mapped[list[str]] = mapped_column(JSONType)
    scope_flows: Mapped[list[str]] = mapped_column(JSONType)
    legal_basis: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    submitted_by: Mapped[str | None] = mapped_column(String(256))
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    reviewed_by: Mapped[str | None] = mapped_column(String(256))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    review_comment: Mapped[str | None] = mapped_column(Text)
