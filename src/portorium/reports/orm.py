"""Signed inspection reports.

A report row is written once, in the transaction that signs its inspection, and never changed. It
holds the frozen inputs the report is built from, the hashes of both, the platform's signature
and the head of the inspection's chain. The columns beside the frozen inputs (the declaration, the
revision, the result, the intelligence category) repeat what the frozen inputs say, for queries;
verification checks that they agree. On PostgreSQL, triggers refuse any change and any report
that is not written as its inspection is signed (migration 0006).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from portorium.db import Base, JSONType, UTCDateTime

_HASH = 64


class InspectionReport(Base):
    """Revision ``n`` of a declaration's report. Revisions are numbered per declaration from 1,
    and each one after the first ``supersedes`` the one before; all are kept."""

    __tablename__ = "inspection_reports"
    __table_args__ = (
        UniqueConstraint("inspection_id", name="uq_inspection_reports_inspection"),
        UniqueConstraint("declaration_id", "revision", name="uq_inspection_reports_revision"),
        Index("ix_inspection_reports_signed_at", "signed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    inspection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("inspections.id", name="fk_inspection_reports_inspection")
    )
    revision: Mapped[int] = mapped_column(Integer)
    supersedes: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("inspection_reports.id", name="fk_inspection_reports_supersedes")
    )
    declaration_id: Mapped[str] = mapped_column(String(64))
    declaration_version: Mapped[int] = mapped_column(Integer)
    """The version inspected."""
    decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("decisions.id", name="fk_inspection_reports_decision")
    )
    controlling_decision_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("decisions.id", name="fk_inspection_reports_controlling_decision")
    )
    office: Mapped[str] = mapped_column(String(64))
    result: Mapped[str] = mapped_column(String(24))
    intelligence_category: Mapped[str | None] = mapped_column(String(41))
    signed_by: Mapped[str] = mapped_column(String(256))
    signed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_sequence: Mapped[int] = mapped_column(Integer)
    """The head of the inspection's chain: its ``signed`` event."""
    last_hash: Mapped[str] = mapped_column(String(_HASH))
    frozen_inputs: Mapped[dict[str, Any]] = mapped_column(JSONType)
    frozen_inputs_sha256: Mapped[str] = mapped_column(String(_HASH))
    report_builder_version: Mapped[int] = mapped_column(Integer)
    report_sha256: Mapped[str] = mapped_column(String(_HASH))
    key_id: Mapped[str] = mapped_column(String(128))
    signature: Mapped[str] = mapped_column(Text)
    """A compact JWS over the report's hash; see ``docs/reports.md``."""
