"""The decision index on PostgreSQL: append-only triggers, and writers that meet.

SQLite in memory shares one connection between threads, so these run on PostgreSQL only.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.index.aggregates import count_closed_days
from portorium.index.orm import DailyCountDay, DecisionFact, RuleSet
from portorium.index.service import write_index
from tests.decision_variants import (
    BASE_POLICY,
    VARIANT_NAMES,
    VARIANT_POLICIES,
    index_decisions,
    variants,
)
from tests.factories import declaration_payload
from tests.support import (
    INTEGRATOR,
    ON_POSTGRES,
    POSTGRES_ONLY_REASON,
    active_policy,
    active_rule,
)

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

LATER = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
THROUGH = date(2026, 6, 30)
WRITERS = 8
_A_COLUMN = {
    "rule_sets": "id",
    "decision_facts": "decision_id",
    "decision_rule_hits": "decision_id",
    "decision_signal_scores": "decision_id",
    "daily_count_days": "day",
    "daily_decision_counts": "day",
    "daily_rule_hit_counts": "day",
}


@pytest.fixture
def indexed(engine: Engine) -> Engine:
    """Every index and count table holds rows."""
    with Session(engine) as session:
        index_decisions(session, variants(apart=timedelta(hours=7)))
        count_closed_days(session, THROUGH, LATER)
    return engine


def _counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            for table in _A_COLUMN
        }


@pytest.mark.parametrize("table", list(_A_COLUMN))
@pytest.mark.parametrize(
    "statement",
    ["UPDATE {table} SET {column} = {column}", "DELETE FROM {table}", "TRUNCATE {table}"],
    ids=["update", "delete", "truncate"],
)
def test_index_and_counts_cannot_be_changed_or_removed(
    indexed: Engine, table: str, statement: str
) -> None:
    before = _counts(indexed)

    with pytest.raises(DBAPIError) as refused, indexed.begin() as connection:
        connection.execute(text(statement.format(table=table, column=_A_COLUMN[table])))

    assert "append-only" in str(refused.value.orig)
    assert all(before.values())
    assert _counts(indexed) == before


def _waiting_on_a_lock(engine: Engine) -> int:
    statement = text(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    with engine.connect() as connection:
        waiting: int = connection.execute(statement).scalar_one()
        return waiting


def test_a_writer_that_meets_an_uncommitted_rule_set_waits_and_does_not_fail(
    engine: Engine,
) -> None:
    every = variants()
    one = every[VARIANT_NAMES.index("rule-hit-with-mandatory-floor")]
    other = every[VARIANT_NAMES.index("same-rule-set-in-another-order")]
    thresholds = PolicyDocument.model_validate(VARIANT_POLICIES[BASE_POLICY]).signal_thresholds
    errors: list[Exception] = []

    def second_writer() -> None:
        try:
            with Session(engine) as second:
                second.add(other)
                second.flush()
                write_index(second, other, thresholds)
                second.commit()
        except Exception as error:
            errors.append(error)

    with Session(engine) as first:
        first.add(one)
        first.flush()
        write_index(first, one, thresholds)
        writer = threading.Thread(target=second_writer)
        writer.start()
        deadline = time.monotonic() + 10
        while not _waiting_on_a_lock(engine) and writer.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        waited = _waiting_on_a_lock(engine)
        first.commit()
    writer.join(timeout=10)

    with Session(engine) as session:
        rule_sets = session.execute(select(func.count()).select_from(RuleSet)).scalar_one()
        facts = session.execute(select(func.count()).select_from(DecisionFact)).scalar_one()
    assert waited == 1
    assert errors == []
    assert (rule_sets, facts) == (1, 2)


def test_concurrent_count_runs_count_each_day_once(engine: Engine) -> None:
    with Session(engine) as session:
        index_decisions(session, variants(apart=timedelta(hours=7)))
    start = threading.Barrier(WRITERS)

    def count(_: int) -> list[date]:
        start.wait(timeout=10)
        with Session(engine) as session:
            return count_closed_days(session, THROUGH, LATER)

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        runs = list(pool.map(count, range(WRITERS)))

    counted = [day for run in runs for day in run]
    with Session(engine) as session:
        days = session.execute(select(DailyCountDay.day)).scalars().all()
    assert sorted(counted) == sorted(days)
    assert len(set(counted)) == len(counted) == (THROUGH - date(2026, 6, 15)).days + 1


def test_concurrent_decisions_that_share_a_rule_set_all_succeed(
    app: FastAPI, client: TestClient
) -> None:
    active_policy(client)
    active_rule(client)
    start = threading.Barrier(WRITERS)

    def decide(number: int) -> int:
        start.wait(timeout=10)
        payload = declaration_payload(declaration_id=f"D-RACE-{number}")
        status: int = (
            TestClient(app).post("/v1/decisions", json=payload, headers=INTEGRATOR).status_code
        )
        return status

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        statuses = list(pool.map(decide, range(WRITERS)))

    with Session(app.state.engine) as session:
        facts = session.execute(select(DecisionFact)).scalars().all()
        rule_sets = session.execute(select(func.count()).select_from(RuleSet)).scalar_one()
    assert statuses == [201] * WRITERS
    assert len(facts) == WRITERS
    assert rule_sets == 1
