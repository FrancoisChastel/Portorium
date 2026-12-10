"""Migration 0004 backfills the decision index with a frozen copy of ``index_rows``.

The copy must give exactly the rows the live derivation gives at index version 1, the version it
records, for every decision a release stored (the golden snapshots) and for every variant of
``tests/decision_variants.py``. Rows derived later follow later versions (``index.rows``).
"""

from __future__ import annotations

import dataclasses
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, Engine, func, inspect, select, text
from sqlalchemy.orm import Session

from portorium.db import create_db_engine
from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore, RuleSet
from portorium.index.rows import FactRow, RuleHitRow, SignalScoreRow, index_rows
from portorium.migrate import alembic_config, upgrade_to_head
from portorium.orm import Base
from tests.decision_variants import DECIDED_AT, VARIANT_NAMES, VARIANT_POLICIES, variants
from tests.golden.snapshot import index_migration, read_snapshot, snapshot_paths
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, TEST_DATABASE_URL

postgres_only = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)
snapshots = pytest.mark.parametrize("path", snapshot_paths(), ids=lambda path: path.stem)

INDEX_TABLES = ("rule_sets", "decision_facts", "decision_rule_hits", "decision_signal_scores")
FROZEN_VERSION = 1
"""The index version migration 0004's frozen copy derives."""
ADDED_BY_0008 = frozenset({"unheld_control_type"})
"""Decision columns the tables these tests store into, at revision 0003, do not have yet."""
_TIMESTAMPS = frozenset({"created_at", "reviewed_at", "decided_at"})


def _typed(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: datetime.fromisoformat(value)
        if key in _TIMESTAMPS and isinstance(value, str)
        else value
        for key, value in row.items()
    }


def _stored(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Policy and decision rows: a golden snapshot's, then the variants' and their policies."""
    tables = read_snapshot(path)["tables"]
    policies = [_typed(row) for row in tables["policy_versions"]]
    decisions = [_typed(row) for row in tables["decisions"]]
    policies += [
        {
            "version": version,
            "document": document,
            "status": "superseded",
            "created_by": "admin-cy",
            "created_at": DECIDED_AT,
            "reviewed_by": "admin-di",
            "reviewed_at": DECIDED_AT,
            "review_comment": None,
        }
        for version, document in VARIANT_POLICIES.items()
    ]
    decisions += [_as_stored(decision) for decision in variants()]
    return policies, decisions


def _store(connection: Connection, path: Path) -> int:
    policies, decisions = _stored(path)
    connection.execute(Base.metadata.tables["policy_versions"].insert(), policies)
    connection.execute(Base.metadata.tables["decisions"].insert(), decisions)
    return len(decisions)


def _rows(row_type: type[Any], stored: Any) -> set[Any]:
    names = [field.name for field in dataclasses.fields(row_type)]
    return {row_type(**{name: getattr(row, name) for name in names}) for row in stored}


def _indexed(session: Session) -> dict[str, Any]:
    """Every index row in the database."""
    return {
        "rule_sets": {row.id: row.rules for row in session.scalars(select(RuleSet))},
        "facts": _rows(FactRow, session.scalars(select(DecisionFact))),
        "hits": _rows(RuleHitRow, session.scalars(select(DecisionRuleHit))),
        "scores": _rows(SignalScoreRow, session.scalars(select(DecisionSignalScore))),
    }


def _live(session: Session) -> dict[str, Any]:
    """The rows the live derivation gives at index version 1 for every stored decision."""
    thresholds = {
        policy.version: PolicyDocument.model_validate(policy.document).signal_thresholds
        for policy in session.scalars(select(PolicyVersion))
    }
    derived = [
        index_rows(decision, thresholds[decision.policy_version], FROZEN_VERSION)
        for decision in session.scalars(select(Decision))
    ]
    return {
        "rule_sets": {rows.rule_set.id: rows.rule_set.rules for rows in derived},
        "facts": {rows.fact for rows in derived},
        "hits": {hit for rows in derived for hit in rows.rule_hits},
        "scores": {score for rows in derived for score in rows.signal_scores},
    }


def _compare(engine: Engine) -> tuple[dict[str, Any], dict[str, Any], int]:
    with Session(engine) as session:
        decisions = session.scalar(select(func.count()).select_from(Decision)) or 0
        return _indexed(session), _live(session), decisions


@snapshots
def test_upgrade_indexes_every_decision_stored_before_it(tmp_path: Path, path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'portorium.db'}"
    command.upgrade(alembic_config(url), "0003")
    engine = create_db_engine(url)
    with engine.begin() as connection:
        stored = _store(connection, path)

    upgrade_to_head(url)

    indexed, live, decisions = _compare(engine)
    engine.dispose()
    assert indexed == live
    assert len(indexed["facts"]) == decisions == stored
    assert len(indexed["rule_sets"]) < decisions
    assert {score.call_status for score in indexed["scores"]} >= {None, "ok", "timeout", "error"}


@snapshots
def test_backfill_in_small_batches_inserts_each_shared_rule_set_once(
    tmp_path: Path, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'portorium.db'}"
    upgrade_to_head(url)
    engine = create_db_engine(url)
    migration = index_migration()
    monkeypatch.setattr(migration, "BATCH_SIZE", 3)

    with engine.begin() as connection:
        stored = _store(connection, path)
        indexed_count = migration.backfill(connection)

    indexed, live, _ = _compare(engine)
    engine.dispose()
    assert indexed_count == stored
    assert indexed == live


def _as_stored(decision: Decision) -> dict[str, Any]:
    """A decision as the migration reads it: the columns a release before 0008 had, as plain
    values."""
    return {
        column.name: getattr(decision, column.name)
        for column in Decision.__table__.columns
        if column.name not in ADDED_BY_0008
    }


def test_frozen_copy_and_live_writer_ignore_the_same_unused_keys() -> None:
    decision = variants()[VARIANT_NAMES.index("score-no-threshold-uses")]
    decision.result = decision.result | {"added_by_a_later_engine": True}
    decision.plugin_calls = [call | {"latency_class": "slow"} for call in decision.plugin_calls]
    document = VARIANT_POLICIES[decision.policy_version]
    thresholds = PolicyDocument.model_validate(document).signal_thresholds

    frozen = index_migration().index_rows(_as_stored(decision), document["signal_thresholds"])
    live = index_rows(decision, thresholds, FROZEN_VERSION)

    # Migration 0008 adds standing_since_version after 0004; version 1 leaves it empty.
    fact = dataclasses.asdict(live.fact)
    assert fact.pop("standing_since_version") is None
    assert frozen["decision_facts"] == [fact]
    assert frozen["decision_signal_scores"] == [dataclasses.asdict(s) for s in live.signal_scores]
    assert frozen["decision_rule_hits"] == [dataclasses.asdict(h) for h in live.rule_hits]
    assert frozen["rule_sets"] == [dataclasses.asdict(live.rule_set)]


@pytest.mark.parametrize(
    ("damage", "named"),
    [
        ({"result": {}}, "not readable (KeyError"),
        ({"result": {"random": "not an object"}}, "not readable"),
        ({"evaluated_rules": [{"version": 1}]}, "not readable (KeyError"),
        ({"policy_version": 999}, "policy version 999 does not exist"),
    ],
    ids=["empty-result", "wrong-shape", "rule-without-id", "missing-policy"],
)
def test_upgrade_stops_on_an_unreadable_decision_and_names_it(
    tmp_path: Path, damage: dict[str, Any], named: str
) -> None:
    url = f"sqlite:///{tmp_path / 'portorium.db'}"
    command.upgrade(alembic_config(url), "0003")
    engine = create_db_engine(url)
    broken = _as_stored(variants()[0]) | damage
    with engine.begin() as connection:
        policies, _ = _stored(snapshot_paths()[0])
        connection.execute(Base.metadata.tables["policy_versions"].insert(), policies)
        connection.execute(Base.metadata.tables["decisions"].insert(), [broken])
    engine.dispose()

    with pytest.raises(RuntimeError, match=f"Decision {broken['id']} cannot be indexed") as stopped:
        upgrade_to_head(url)

    assert named in str(stopped.value)


def _schema_differences(engine: Engine) -> list[object]:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))


def _triggers(engine: Engine) -> int:
    statement = text(
        "SELECT count(*) FROM pg_trigger WHERE tgrelid = CAST(:table AS regclass)"
        " AND NOT tgisinternal"
    )
    with engine.connect() as connection:
        return sum(
            connection.execute(statement, {"table": table}).scalar_one() for table in INDEX_TABLES
        )


@postgres_only
@snapshots
def test_backfill_on_postgresql_gives_the_live_writers_rows_across_a_round_trip(
    engine: Engine, path: Path
) -> None:
    assert TEST_DATABASE_URL is not None
    config = alembic_config(TEST_DATABASE_URL)
    try:
        command.downgrade(config, "0003")
        rolled_back = set(inspect(engine).get_table_names())
        with engine.begin() as connection:
            stored = _store(connection, path)
        upgrade_to_head(TEST_DATABASE_URL)
        first = _compare(engine)
        command.downgrade(config, "0003")
        upgrade_to_head(TEST_DATABASE_URL)
        second = _compare(engine)
    finally:
        upgrade_to_head(TEST_DATABASE_URL)

    indexed, live, decisions = first
    assert rolled_back.isdisjoint(INDEX_TABLES)
    assert indexed == live
    assert len(indexed["facts"]) == decisions == stored
    assert second == first
    assert _triggers(engine) == 2 * len(INDEX_TABLES)
    assert _schema_differences(engine) == []
