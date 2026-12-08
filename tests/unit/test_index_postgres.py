"""The decision index on PostgreSQL: append-only triggers, foreign keys, and writers that meet.

SQLite in memory shares one connection between threads and does not enforce foreign keys, so
these run on PostgreSQL only.
"""

from __future__ import annotations

import dataclasses
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, insert, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.index.orm import DecisionFact, DecisionRuleHit, RuleSet
from portorium.index.rows import index_rows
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

WRITERS = 8
_A_COLUMN = {
    "rule_sets": "id",
    "decision_facts": "decision_id",
    "decision_rule_hits": "decision_id",
    "decision_signal_scores": "decision_id",
}
_THRESHOLDS = PolicyDocument.model_validate(VARIANT_POLICIES[BASE_POLICY]).signal_thresholds


@pytest.fixture
def indexed(engine: Engine) -> Engine:
    """Every index table holds rows."""
    with Session(engine) as session:
        index_decisions(session, variants())
    return engine


def _counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            for table in (*_A_COLUMN, "decisions")
        }


def _refused(engine: Engine, statement: str) -> str:
    before = _counts(engine)
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        connection.execute(text(statement))
    assert all(before.values())
    assert _counts(engine) == before
    return str(refused.value.orig)


@pytest.mark.parametrize("table", list(_A_COLUMN))
@pytest.mark.parametrize(
    "statement",
    ["UPDATE {table} SET {column} = {column}", "DELETE FROM {table}", "TRUNCATE {table} CASCADE"],
    ids=["update", "delete", "truncate-cascade"],
)
def test_index_rows_cannot_be_changed_or_removed(
    indexed: Engine, table: str, statement: str
) -> None:
    message = _refused(indexed, statement.format(table=table, column=_A_COLUMN[table]))

    assert "append-only" in message


@pytest.mark.parametrize("table", list(_A_COLUMN))
def test_truncating_a_table_of_the_index_is_refused(indexed: Engine, table: str) -> None:
    _refused(indexed, f"TRUNCATE {table}")


def test_truncating_decisions_with_cascade_is_refused_by_the_triggers(indexed: Engine) -> None:
    assert "append-only" in _refused(indexed, "TRUNCATE decisions CASCADE")


def test_fact_for_a_decision_that_does_not_exist_is_refused(engine: Engine) -> None:
    rows = index_rows(variants()[0], _THRESHOLDS)
    with Session(engine) as session:
        session.execute(insert(RuleSet), [dataclasses.asdict(rows.rule_set)])

        with pytest.raises(IntegrityError, match="fk_decision_facts_decision"):
            session.execute(insert(DecisionFact), [dataclasses.asdict(rows.fact)])


def test_rule_hit_without_its_fact_is_refused(engine: Engine) -> None:
    decision = variants()[VARIANT_NAMES.index("rule-hit-with-mandatory-floor")]
    (hit,) = index_rows(decision, _THRESHOLDS).rule_hits
    with Session(engine) as session:
        session.add(decision)
        session.flush()

        with pytest.raises(IntegrityError, match="fk_decision_rule_hits_fact"):
            session.execute(insert(DecisionRuleHit), [dataclasses.asdict(hit)])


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
    errors: list[Exception] = []

    def second_writer() -> None:
        try:
            with Session(engine) as second:
                second.add(other)
                second.flush()
                write_index(second, other, _THRESHOLDS)
                second.commit()
        except Exception as error:
            errors.append(error)

    with Session(engine) as first:
        first.add(one)
        first.flush()
        write_index(first, one, _THRESHOLDS)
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
