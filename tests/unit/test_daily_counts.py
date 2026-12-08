"""Daily counts make statistics fast without changing them.

A statistic for ``as_of`` adds the counts of closed, counted days and counts the facts for the
rest. It must give exactly what counting the facts alone gives, whatever has been counted.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.index.aggregates import (
    DecisionCount,
    RuleHitCount,
    count_closed_days,
    decision_counts,
    last_closed_day,
    rule_hit_counts,
)
from portorium.index.orm import DailyCountDay, DailyDecisionCount, DailyRuleHitCount
from portorium.index.rows import index_rows
from tests.decision_variants import (
    DECIDED_AT,
    VARIANT_POLICIES,
    index_decisions,
    stored_decision,
    variants,
)
from tests.factories import declaration

SEVEN_HOURS = timedelta(hours=7)
"""Thirteen variants seven hours apart span four days, 15 to 19 June 2026."""
LATER = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


def _facts_alone(
    decisions: Sequence[Decision], as_of: datetime
) -> tuple[list[DecisionCount], list[RuleHitCount]]:
    """The counts, straight from each decision's index rows."""
    by_outcome: Counter[tuple[int, str, str, bool, str, str]] = Counter()
    hits: Counter[tuple[str, int]] = Counter()
    selected_hits: Counter[tuple[str, int]] = Counter()
    for decision in decisions:
        if decision.decided_at > as_of:
            continue
        document = PolicyDocument.model_validate(VARIANT_POLICIES[decision.policy_version])
        rows = index_rows(decision, document.signal_thresholds)
        fact = rows.fact
        key = (fact.policy_version, fact.rule_set_id, fact.segment, fact.selected)
        by_outcome[(*key, fact.channel, fact.control_type)] += 1
        for hit in rows.rule_hits:
            hits[(hit.rule_id, hit.version)] += 1
            selected_hits[(hit.rule_id, hit.version)] += int(fact.selected)
    return (
        [DecisionCount(*key, decisions=n) for key, n in sorted(by_outcome.items())],
        [
            RuleHitCount(*key, hits=n, selected_hits=selected_hits[key])
            for key, n in sorted(hits.items())
        ],
    )


def _as_ofs() -> list[datetime]:
    """Every five hours across the decisions, and the edges of each day."""
    every_five_hours = [DECIDED_AT + timedelta(hours=hours) for hours in range(-5, 110, 5)]
    midnights = [datetime(2026, 6, day, tzinfo=UTC) for day in range(15, 21)]
    edges = [
        midnight + timedelta(microseconds=delta) for midnight in midnights for delta in (-1, 0)
    ]
    return [*every_five_hours, *edges, LATER]


def _statistics(
    session: Session, as_of: datetime
) -> tuple[list[DecisionCount], list[RuleHitCount]]:
    return decision_counts(session, as_of), rule_hit_counts(session, as_of)


def _assert_equal_to_facts_alone(session: Session, decisions: Sequence[Decision]) -> None:
    for as_of in _as_ofs():
        assert _statistics(session, as_of) == _facts_alone(decisions, as_of), as_of


def test_statistics_give_the_same_counts_before_during_and_after_counting(
    session: Session,
) -> None:
    decisions = variants(apart=SEVEN_HOURS)
    index_decisions(session, decisions)
    _assert_equal_to_facts_alone(session, decisions)

    partly = count_closed_days(session, date(2026, 6, 16), LATER)
    _assert_equal_to_facts_alone(session, decisions)
    rest = count_closed_days(session, date(2026, 6, 30), LATER)
    _assert_equal_to_facts_alone(session, decisions)

    assert partly == [date(2026, 6, 15), date(2026, 6, 16)]
    assert rest == [date(2026, 6, 15) + timedelta(days=n) for n in range(2, 16)]
    assert session.execute(select(func.count()).select_from(DailyDecisionCount)).scalar_one() > 0
    assert session.execute(select(func.count()).select_from(DailyRuleHitCount)).scalar_one() > 0


def test_decision_on_a_day_before_every_counted_day_is_still_counted_from_facts(
    session: Session,
) -> None:
    decisions = variants(apart=SEVEN_HOURS)
    index_decisions(session, decisions)
    count_closed_days(session, date(2026, 6, 30), LATER)
    early = stored_decision(
        "00000000-0000-0000-0002-000000000001",
        subject=declaration(declaration_id="D-EARLY"),
        decided_at=DECIDED_AT - timedelta(days=3),
    )

    index_decisions(session, [early])

    _assert_equal_to_facts_alone(session, [*decisions, early])


def test_only_closed_days_are_counted() -> None:
    assert last_closed_day(datetime(2026, 6, 17, 0, 5, tzinfo=UTC)) == date(2026, 6, 15)
    assert last_closed_day(datetime(2026, 6, 17, 0, 10, tzinfo=UTC)) == date(2026, 6, 16)
    assert last_closed_day(datetime(2026, 6, 17, 23, 59, tzinfo=UTC)) == date(2026, 6, 16)


def test_counting_stops_at_the_last_closed_day_whatever_through_says(session: Session) -> None:
    index_decisions(session, variants(apart=SEVEN_HOURS))
    morning_of_the_17th = datetime(2026, 6, 17, 9, 0, tzinfo=UTC)

    counted = count_closed_days(session, date(2026, 6, 30), morning_of_the_17th)

    assert counted == [date(2026, 6, 15), date(2026, 6, 16)]


def test_counting_again_counts_nothing_and_changes_nothing(session: Session) -> None:
    index_decisions(session, variants(apart=SEVEN_HOURS))
    count_closed_days(session, date(2026, 6, 30), LATER)
    before = session.execute(select(DailyDecisionCount.day, DailyDecisionCount.decisions)).all()

    again = count_closed_days(session, date(2026, 6, 30), LATER)

    after = session.execute(select(DailyDecisionCount.day, DailyDecisionCount.decisions)).all()
    assert again == []
    assert sorted(after) == sorted(before)


def test_day_without_decisions_is_recorded_as_counted(session: Session) -> None:
    first = stored_decision("00000000-0000-0000-0002-000000000001", decided_at=DECIDED_AT)
    third = stored_decision(
        "00000000-0000-0000-0002-000000000002",
        subject=declaration(declaration_id="D-THIRD-DAY"),
        decided_at=DECIDED_AT + timedelta(days=2),
    )
    index_decisions(session, [first, third])

    counted = count_closed_days(session, date(2026, 6, 17), LATER)

    days = session.execute(select(DailyCountDay.day).order_by(DailyCountDay.day)).scalars().all()
    rows = session.execute(select(DailyDecisionCount.day)).scalars().all()
    assert counted == days == [date(2026, 6, 15), date(2026, 6, 16), date(2026, 6, 17)]
    assert sorted(rows) == [date(2026, 6, 15), date(2026, 6, 17)]


def test_nothing_to_count_without_decisions(session: Session) -> None:
    assert count_closed_days(session, date(2026, 6, 30), LATER) == []
    assert decision_counts(session, LATER) == []
    assert rule_hit_counts(session, LATER) == []
