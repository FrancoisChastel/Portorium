"""The decision index.

Every table here is append-only: rows are inserted with the decision they describe and never
changed. On PostgreSQL, triggers refuse ``UPDATE``, ``DELETE`` and ``TRUNCATE`` on all of them
(migration 0004). Foreign keys tie each fact to its decision and its rule set, and each rule hit
and signal score to its fact, so no index row can describe a decision that does not exist.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from portorium.db import Base, JSONType, UTCDateTime

_HASH = 64
_CODE = 32
_SELECTED = text("selected")


def _fact_id(table: str) -> Mapped[str]:
    return mapped_column(
        String(36),
        ForeignKey("decision_facts.decision_id", name=f"fk_{table}_fact"),
        primary_key=True,
    )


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
        Index(
            "ix_decision_facts_selected",
            "declaration_id",
            "declaration_version",
            "decided_at",
            postgresql_where=_SELECTED,
            sqlite_where=_SELECTED,
        ),
    )

    decision_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("decisions.id", name="fk_decision_facts_decision"),
        primary_key=True,
    )
    declaration_id: Mapped[str] = mapped_column(String(64))
    declaration_version: Mapped[int] = mapped_column(Integer)
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime)
    policy_version: Mapped[int] = mapped_column(Integer)
    rule_set_id: Mapped[str] = mapped_column(
        String(_HASH), ForeignKey("rule_sets.id", name="fk_decision_facts_rule_set")
    )
    segment: Mapped[str] = mapped_column(Text)
    rate: Mapped[float] = mapped_column(Float)
    selected: Mapped[bool] = mapped_column(Boolean)
    baseline_channel: Mapped[str] = mapped_column(String(_CODE))
    baseline_control_type: Mapped[str] = mapped_column(String(_CODE))
    channel: Mapped[str] = mapped_column(String(_CODE))
    control_type: Mapped[str] = mapped_column(String(_CODE))
    basis_layer: Mapped[str] = mapped_column(String(16))
    index_version: Mapped[int] = mapped_column(Integer)
    """The derivation these rows follow; see ``portorium.index.rows``."""
    standing_since_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """Since index version 2: the version a standing holds the control since (ADR 0015)."""


class DecisionRuleHit(Base):
    __tablename__ = "decision_rule_hits"
    __table_args__ = (Index("ix_decision_rule_hits_rule", "rule_id", "version"),)

    decision_id: Mapped[str] = _fact_id("decision_rule_hits")
    rule_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    channel: Mapped[str] = mapped_column(String(_CODE))
    control_type: Mapped[str] = mapped_column(String(_CODE))
    mandatory: Mapped[bool] = mapped_column(Boolean)


class DecisionSignalScore(Base):
    __tablename__ = "decision_signal_scores"
    __table_args__ = (Index("ix_decision_signal_scores_signal", "signal"),)

    decision_id: Mapped[str] = _fact_id("decision_signal_scores")
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    plugin_id: Mapped[str] = mapped_column(String(63))
    signal: Mapped[str | None] = mapped_column(String(127))
    score: Mapped[float | None] = mapped_column(Float)
    call_status: Mapped[str | None] = mapped_column(String(32))
    threshold_met: Mapped[bool] = mapped_column(Boolean)
