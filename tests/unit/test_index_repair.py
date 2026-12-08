"""``portorium index backfill`` indexes the stored decisions that have no index rows.

A version older than 0004 writes decisions without an index; one that runs during or after the
upgrade leaves such decisions behind. The repair derives their rows with the live writer, oldest
first, and leaves every decision already indexed alone.
"""

from __future__ import annotations

import dataclasses

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore
from portorium.index.rows import FactRow, index_rows
from portorium.index.service import backfill_missing
from tests.decision_variants import (
    DECIDED_AT,
    VARIANT_POLICIES,
    index_decisions,
    store_policies,
    stored_decision,
    variants,
)
from tests.factories import declaration


def _count(session: Session, table: type[object]) -> int:
    return session.execute(select(func.count()).select_from(table)).scalar_one()


def _facts(session: Session) -> set[FactRow]:
    names = [field.name for field in dataclasses.fields(FactRow)]
    stored = session.execute(select(DecisionFact)).scalars()
    return {FactRow(**{name: getattr(fact, name) for name in names}) for fact in stored}


def _expected_facts(session: Session) -> set[FactRow]:
    return {
        index_rows(
            decision,
            PolicyDocument.model_validate(
                VARIANT_POLICIES[decision.policy_version]
            ).signal_thresholds,
        ).fact
        for decision in session.execute(select(Decision)).scalars()
    }


def test_repair_indexes_only_the_decisions_without_an_index(session: Session) -> None:
    store_policies(session)
    every = variants()
    index_decisions(session, every[:4])
    simultaneous = [
        stored_decision(
            f"00000000-0000-0000-0004-{number:012d}",
            subject=declaration(declaration_id=f"D-SAME-TIME-{number}"),
            decided_at=DECIDED_AT,
        )
        for number in (3, 1, 2)
    ]
    session.add_all([*every[4:], *simultaneous])
    session.commit()

    indexed = backfill_missing(session, batch_size=2)

    assert indexed == len(every) - 4 + len(simultaneous)
    assert _count(session, DecisionFact) == len(every) + len(simultaneous)
    assert _facts(session) == _expected_facts(session)
    assert _count(session, DecisionRuleHit) > 0
    assert _count(session, DecisionSignalScore) > 0


def test_repair_run_again_indexes_nothing(session: Session) -> None:
    store_policies(session)
    session.add_all(variants())
    session.commit()
    backfill_missing(session)

    assert backfill_missing(session) == 0
    assert _count(session, DecisionFact) == len(variants())


def test_decision_whose_policy_cannot_be_read_stops_the_repair_and_is_named(
    session: Session,
) -> None:
    orphan = stored_decision("00000000-0000-0000-0004-000000000009")
    session.add(orphan)
    session.commit()

    with pytest.raises(ValueError, match=orphan.id):
        backfill_missing(session)
