"""The decision index and its daily counts.

Every table here is append-only: rows are inserted with the decision they describe, or when a
closed day is counted, and never changed. On PostgreSQL, triggers refuse ``UPDATE``, ``DELETE``
and ``TRUNCATE`` on all of them (migration 0004).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from portorium.db import Base, JSONType, UTCDateTime

_HASH = 64
_CODE = 32
_RULE_ID = 64


def _decision_id() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True)


class RuleSet(Base):
    """A set of rule versions evaluated together; shared by every decision that evaluated it."""

    __tablename__ = "rule_sets"

    id: Mapped[str] = mapped_column(String(_HASH), primary_key=True)
    rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONType)


class DecisionFact(Base):
    __tablename__ = "decision_facts"
    __table_args__ = (
        Index("ix_decision_facts_decided_at", "decided_at"),
        Index("ix_decision_facts_segment", "segment"),
        Index("ix_decision_facts_declaration", "declaration_id", "declaration_version"),
    )

    decision_id: Mapped[str] = _decision_id()
    declaration_id: Mapped[str] = mapped_column(String(64))
    declaration_version: Mapped[int] = mapped_column(Integer)
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime)
    policy_version: Mapped[int] = mapped_column(Integer)
    rule_set_id: Mapped[str] = mapped_column(String(_HASH))
    segment: Mapped[str] = mapped_column(Text)
    rate: Mapped[float] = mapped_column(Float)
    selected: Mapped[bool] = mapped_column(Boolean)
    baseline_channel: Mapped[str] = mapped_column(String(_CODE))
    baseline_control_type: Mapped[str] = mapped_column(String(_CODE))
    channel: Mapped[str] = mapped_column(String(_CODE))
    control_type: Mapped[str] = mapped_column(String(_CODE))
    basis_layer: Mapped[str] = mapped_column(String(16))


class DecisionRuleHit(Base):
    __tablename__ = "decision_rule_hits"
    __table_args__ = (Index("ix_decision_rule_hits_rule", "rule_id", "version"),)

    decision_id: Mapped[str] = _decision_id()
    rule_id: Mapped[str] = mapped_column(String(_RULE_ID), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    channel: Mapped[str] = mapped_column(String(_CODE))
    control_type: Mapped[str] = mapped_column(String(_CODE))
    mandatory: Mapped[bool] = mapped_column(Boolean)


class DecisionSignalScore(Base):
    __tablename__ = "decision_signal_scores"
    __table_args__ = (Index("ix_decision_signal_scores_signal", "signal"),)

    decision_id: Mapped[str] = _decision_id()
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    plugin_id: Mapped[str] = mapped_column(String(63))
    signal: Mapped[str | None] = mapped_column(String(127))
    score: Mapped[float | None] = mapped_column(Float)
    call_status: Mapped[str | None] = mapped_column(String(32))
    threshold_met: Mapped[bool] = mapped_column(Boolean)


class DailyCountDay(Base):
    """A closed UTC day whose counts are complete. Its counts were written with it."""

    __tablename__ = "daily_count_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    counted_at: Mapped[datetime] = mapped_column(UTCDateTime)


class DailyDecisionCount(Base):
    __tablename__ = "daily_decision_counts"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    policy_version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    rule_set_id: Mapped[str] = mapped_column(String(_HASH), primary_key=True)
    segment: Mapped[str] = mapped_column(Text, primary_key=True)
    selected: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    channel: Mapped[str] = mapped_column(String(_CODE), primary_key=True)
    control_type: Mapped[str] = mapped_column(String(_CODE), primary_key=True)
    decisions: Mapped[int] = mapped_column(Integer)


class DailyRuleHitCount(Base):
    __tablename__ = "daily_rule_hit_counts"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(_RULE_ID), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    hits: Mapped[int] = mapped_column(Integer)
    selected_hits: Mapped[int] = mapped_column(Integer)
