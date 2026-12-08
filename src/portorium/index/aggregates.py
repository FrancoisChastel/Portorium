"""Daily counts of decisions and rule hits, so statistics stay fast as decisions accumulate.

Only closed UTC days are counted. A day's counts are written once, in the same transaction as its
row in ``daily_count_days``, and never changed. A statistic for ``as_of`` adds the counts of the
counted days that ended by ``as_of`` and counts the decision facts for everything else, so it
gives exactly what counting the facts alone would give.

These counts are per decision. The control group counts declarations, once each; see
``control_group``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, case, func, insert, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from portorium.index.orm import (
    DailyCountDay,
    DailyDecisionCount,
    DailyRuleHitCount,
    DecisionFact,
    DecisionRuleHit,
)

DAY_CLOSES_AFTER = timedelta(minutes=10)
"""A decision is timed before its plugins are called (up to 30 seconds) and written after. A day
is counted only ten minutes after it ends, once its last decisions have been written."""

ONE_DAY = timedelta(days=1)
_FACT_KEYS = (
    DecisionFact.policy_version,
    DecisionFact.rule_set_id,
    DecisionFact.segment,
    DecisionFact.selected,
    DecisionFact.channel,
    DecisionFact.control_type,
)
_COUNT_KEYS = tuple(getattr(DailyDecisionCount, key.key) for key in _FACT_KEYS)
_HIT_KEYS = (DecisionRuleHit.rule_id, DecisionRuleHit.version)


@dataclass(frozen=True, slots=True)
class DecisionCount:
    policy_version: int
    rule_set_id: str
    segment: str
    selected: bool
    channel: str
    control_type: str
    decisions: int


@dataclass(frozen=True, slots=True)
class RuleHitCount:
    rule_id: str
    version: int
    hits: int
    selected_hits: int
    """Hits on decisions the random draw also selected."""


def last_closed_day(now: datetime) -> date:
    return (now.astimezone(UTC) - DAY_CLOSES_AFTER).date() - ONE_DAY


def _start(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


def _fact_counts(session: Session, where: Sequence[ColumnElement[bool]]) -> Sequence[Any]:
    statement = select(*_FACT_KEYS, func.count()).where(*where).group_by(*_FACT_KEYS)
    return session.execute(statement).all()


def _hit_counts(session: Session, where: Sequence[ColumnElement[bool]]) -> Sequence[Any]:
    selected = func.count(case((DecisionFact.selected.is_(True), 1)))
    statement = (
        select(*_HIT_KEYS, func.count(), selected)
        .join(DecisionFact, DecisionFact.decision_id == DecisionRuleHit.decision_id)
        .where(*where)
        .group_by(*_HIT_KEYS)
    )
    return session.execute(statement).all()


def _count_day(session: Session, day: date, now: datetime) -> bool:
    """Write one day's counts. False if another run counted it first."""
    within = [
        DecisionFact.decided_at >= _start(day),
        DecisionFact.decided_at < _start(day + ONE_DAY),
    ]
    try:
        session.add(DailyCountDay(day=day, counted_at=now))
        session.flush()
    except IntegrityError:
        session.rollback()
        return False
    names = [key.key for key in _FACT_KEYS]
    decisions = [
        {"day": day, **dict(zip(names, row[:-1], strict=True)), "decisions": row[-1]}
        for row in _fact_counts(session, within)
    ]
    hits = [
        {"day": day, "rule_id": rule_id, "version": version, "hits": n, "selected_hits": selected}
        for rule_id, version, n, selected in _hit_counts(session, within)
    ]
    for table, rows in ((DailyDecisionCount, decisions), (DailyRuleHitCount, hits)):
        if rows:
            session.execute(insert(table), rows)
    session.commit()
    return True


def count_closed_days(session: Session, through: date, now: datetime) -> list[date]:
    """Count every closed day up to ``through`` that is not counted yet, one transaction per
    day, from the day of the first decision. Returns the days counted by this call."""
    through = min(through, last_closed_day(now))
    first: datetime | None = session.scalar(select(func.min(DecisionFact.decided_at)))
    if first is None:
        return []
    counted = set(session.execute(select(DailyCountDay.day)).scalars())
    days = (first.date() + timedelta(days=n) for n in range((through - first.date()).days + 1))
    return [day for day in days if day not in counted and _count_day(session, day, now)]


def _counted_spans(session: Session, before: date) -> list[tuple[datetime, datetime]]:
    """The counted days before ``before``, merged into ``[start, end)`` spans."""
    days = session.execute(
        select(DailyCountDay.day).where(DailyCountDay.day < before).order_by(DailyCountDay.day)
    ).scalars()
    spans: list[tuple[datetime, datetime]] = []
    for day in days:
        start, end = _start(day), _start(day + ONE_DAY)
        if spans and spans[-1][1] == start:
            start = spans.pop()[0]
        spans.append((start, end))
    return spans


def _not_counted(session: Session, as_of: datetime) -> list[ColumnElement[bool]]:
    spans = _counted_spans(session, as_of.astimezone(UTC).date())
    decided = DecisionFact.decided_at
    return [decided <= as_of, *(or_(decided < start, decided >= end) for start, end in spans)]


def _summed(parts: Iterable[Sequence[Any]], keys: int) -> list[tuple[Any, ...]]:
    """Rows of ``keys`` key columns then counts, with the counts of equal keys added up."""
    totals: dict[tuple[Any, ...], tuple[int, ...]] = {}
    for rows in parts:
        for row in rows:
            key, counts = tuple(row[:keys]), tuple(int(count) for count in row[keys:])
            known = totals.get(key, (0,) * len(counts))
            totals[key] = tuple(a + b for a, b in zip(known, counts, strict=True))
    return [(*key, *counts) for key, counts in sorted(totals.items())]


def decision_counts(session: Session, as_of: datetime) -> list[DecisionCount]:
    """Decisions taken by ``as_of``, by policy version, rule set, segment, selection and outcome."""
    counted = session.execute(
        select(*_COUNT_KEYS, func.sum(DailyDecisionCount.decisions))
        .where(DailyDecisionCount.day < as_of.astimezone(UTC).date())
        .group_by(*_COUNT_KEYS)
    ).all()
    rest = _fact_counts(session, _not_counted(session, as_of))
    return [DecisionCount(*row) for row in _summed([counted, rest], len(_FACT_KEYS))]


def rule_hit_counts(session: Session, as_of: datetime) -> list[RuleHitCount]:
    """Hits by rule version on decisions taken by ``as_of``, and how many were also selected."""
    keys = (DailyRuleHitCount.rule_id, DailyRuleHitCount.version)
    counted = session.execute(
        select(*keys, func.sum(DailyRuleHitCount.hits), func.sum(DailyRuleHitCount.selected_hits))
        .where(DailyRuleHitCount.day < as_of.astimezone(UTC).date())
        .group_by(*keys)
    ).all()
    rest = _hit_counts(session, _not_counted(session, as_of))
    return [RuleHitCount(*row) for row in _summed([counted, rest], len(_HIT_KEYS))]
