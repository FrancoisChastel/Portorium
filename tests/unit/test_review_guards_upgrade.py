"""Upgrading to 0007 checks the policy and rule versions a database already holds.

Before 0007 nothing kept a policy or rule version from being written without its review, so a
released database may hold one. 0007 adds its CHECK constraints NOT VALID, looks for stored rows
that break them, and stops, naming the table, each row (at most 50 per rule) and the rule it
breaks; only then does it validate them. It first locks both tables, waiting at most 10 seconds.
The upgrade runs in one transaction, so a stop changes nothing, and ``portorium db upgrade``
prints why it stopped, without a traceback.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text

from portorium.db import utcnow
from portorium.migrate import UpgradeStopped, alembic_config, upgrade_to_head
from portorium.orm import Base
from tests.factories import comparison, policy_payload
from tests.golden.snapshot import GOLDEN_DIR, load_tables, read_snapshot
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, TEST_DATABASE_URL, settings_values

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

BEFORE = "0006"
TABLES = ("policy_versions", "rule_versions")
CHECKS = {
    "policy_versions": ("status", "review", "two_people"),
    "rule_versions": ("status", "submission", "review", "two_people"),
}
REPOSITORY = Path(__file__).resolve().parents[2]
ONE_UNREVIEWED_POLICY = (
    "Migration 0007 stopped: stored policy or rule versions break the review rules it adds."
    " Nothing was changed. Portorium's services never write such a row; investigate each one"
    " before upgrading (see the upgrade note for migration 0007 in CHANGELOG.md).\n"
    "- policy_versions: a named reviewer and a review time out of draft, and no review in draft"
    " (ck_policy_versions_review): version 1"
)
TABLES_IN_USE = (
    "Migration 0007 stopped: policy_versions and rule_versions are in use by other transactions"
    " (no lock within 10s). Nothing was changed. Stop every instance of the service and run the"
    " upgrade again, or retry when nothing else is using these tables."
)
_CONSTRAINTS = text(
    "SELECT conname, convalidated FROM pg_constraint"
    " WHERE conrelid IN (CAST('policy_versions' AS regclass), CAST('rule_versions' AS regclass))"
    " AND contype = 'c' AND conname <> 'ck_rule_versions_expiry'"
)


def _state(engine: Engine) -> tuple[str, dict[str, bool], dict[str, int]]:
    """The revision, the new CHECK constraints with whether each is validated, the row counts."""
    with engine.connect() as connection:
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        constraints: dict[str, bool] = dict(connection.execute(_CONSTRAINTS).tuples().all())
        counts = {
            table: connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            for table in TABLES
        }
    return revision, constraints, counts


def _empty(engine: Engine) -> None:
    with engine.begin() as connection:
        for table in TABLES:
            connection.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
        connection.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY"))
        for table in TABLES:
            connection.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER USER"))


@pytest.fixture
def before_0007(engine: Engine) -> Iterator[Engine]:
    """The database as a release before 0007 left it. Afterwards the rows the test stored in
    policy and rule versions are removed, and the database is put back at head."""
    assert TEST_DATABASE_URL is not None
    command.downgrade(alembic_config(TEST_DATABASE_URL), BEFORE)
    try:
        yield engine
    finally:
        _empty(engine)
        upgrade_to_head(TEST_DATABASE_URL)


def _policy(version: int, status: str, reviewer: str | None = "admin-b") -> dict[str, Any]:
    """A policy version written by ``admin-a``; ``reviewer`` and the review time go together."""
    return {
        "version": version,
        "document": policy_payload(),
        "status": status,
        "created_by": "admin-a",
        "created_at": utcnow(),
        "reviewed_by": reviewer,
        "reviewed_at": None if reviewer is None else utcnow(),
        "review_comment": None,
    }


def _rule(
    rule_id: str, status: str, submitter: str | None = "author", reviewer: str | None = "reviewer"
) -> dict[str, Any]:
    """Version 1 of a rule written by ``author``; each name comes with its time."""
    return {
        "rule_id": rule_id,
        "version": 1,
        "title": "t",
        "hypothesis": "h",
        "expression": comparison("hs.chapter", "equals", "64"),
        "channel": "orange",
        "control_type": "documentary",
        "mandatory": True,
        "valid_from": utcnow(),
        "valid_until": None,
        "scope_offices": [],
        "scope_flows": [],
        "legal_basis": None,
        "tags": [],
        "status": status,
        "created_by": "author",
        "created_at": utcnow(),
        "submitted_by": submitter,
        "submitted_at": None if submitter is None else utcnow(),
        "reviewed_by": reviewer,
        "reviewed_at": None if reviewer is None else utcnow(),
        "review_comment": None,
    }


def _store(engine: Engine, rows: dict[str, list[dict[str, Any]]]) -> None:
    """Insert rows directly, as nothing before 0007 prevented."""
    with engine.begin() as connection:
        for table, values in rows.items():
            connection.execute(Base.metadata.tables[table].insert(), values)


def _stopped(engine: Engine) -> str:
    assert TEST_DATABASE_URL is not None
    with pytest.raises(UpgradeStopped) as stopped:
        upgrade_to_head(TEST_DATABASE_URL)
    return str(stopped.value)


def _upgrade_from_the_command_line() -> subprocess.CompletedProcess[str]:
    """``portorium db upgrade`` as an operator runs it, configured through the environment."""
    assert TEST_DATABASE_URL is not None
    values = settings_values(database_url=TEST_DATABASE_URL, plugin_allowed_hosts="")
    environment = {name: value for name, value in os.environ.items() if "PORTORIUM_" not in name}
    environment |= {
        f"PORTORIUM_{name.upper()}": str(value)
        for name, value in values.items()
        if value is not None
    }
    portorium = str(Path(sys.executable).parent / "portorium")
    return subprocess.run(  # noqa: S603
        [portorium, "db", "upgrade"],
        env=environment,
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_a_database_holding_what_0_1_stored_is_upgraded_and_its_constraints_validated(
    before_0007: Engine,
) -> None:
    assert TEST_DATABASE_URL is not None
    load_tables(before_0007, read_snapshot(GOLDEN_DIR / "v0.1.0.json")["tables"])
    _, _, stored = _state(before_0007)

    upgrade_to_head(TEST_DATABASE_URL)

    revision, constraints, counts = _state(before_0007)
    assert (
        revision
        == ScriptDirectory.from_config(alembic_config(TEST_DATABASE_URL)).get_current_head()
    )
    assert constraints == {
        f"ck_{table}_{name}": True for table, names in CHECKS.items() for name in names
    }
    assert counts == stored == {"policy_versions": 2, "rule_versions": 4}


def test_an_active_policy_that_skipped_review_stops_the_upgrade_and_changes_nothing(
    before_0007: Engine,
) -> None:
    _store(before_0007, {"policy_versions": [_policy(1, "active", reviewer=None)]})

    message = _stopped(before_0007)

    assert message == ONE_UNREVIEWED_POLICY
    assert _state(before_0007) == (BEFORE, {}, {"policy_versions": 1, "rule_versions": 0})


def test_every_stored_row_that_breaks_a_rule_is_named_with_the_rule(before_0007: Engine) -> None:
    _store(
        before_0007,
        {
            "policy_versions": [
                _policy(1, "active", reviewer=None),
                _policy(2, "superseded", reviewer="admin-a"),
                _policy(3, "bogus"),
                _policy(4, "draft"),
                _policy(5, "rejected", reviewer="admin-a"),
                _policy(6, "draft", reviewer=None),
                _policy(7, "superseded", reviewer=""),
            ],
            "rule_versions": [
                _rule("R-A", "active", submitter=None, reviewer=None),
                _rule("R-B", "active", reviewer="author"),
                _rule("R-C", "paused", submitter="submitter", reviewer="submitter"),
                _rule("R-D", "in_review", submitter=None, reviewer=None),
                _rule("R-E", "published"),
                _rule("R-F", "draft", reviewer=None),
                _rule("R-G", "active"),
                _rule("R-H", "rejected", reviewer="author"),
                _rule("R-I", "draft", submitter=None, reviewer=None),
                _rule("R-J", "retired", reviewer=""),
                _rule("R-K", "in_review", submitter="", reviewer=None),
            ],
        },
    )

    lines = _stopped(before_0007).splitlines()[1:]

    assert lines == [
        "- policy_versions: a known status (ck_policy_versions_status): version 3",
        "- policy_versions: a named reviewer and a review time out of draft, and no review in draft"
        " (ck_policy_versions_review): version 1, version 4, version 7",
        "- policy_versions: an active or superseded version approved by someone other than its"
        " author (ck_policy_versions_two_people): version 2",
        "- rule_versions: a known status (ck_rule_versions_status): R-E version 1",
        "- rule_versions: a named submitter and a submission time out of draft, and none in draft"
        " (ck_rule_versions_submission): R-A version 1, R-D version 1, R-F version 1,"
        " R-K version 1",
        "- rule_versions: a named reviewer and a review time once reviewed, and no review before"
        " (ck_rule_versions_review): R-A version 1, R-J version 1",
        "- rule_versions: a published version approved by someone other than its author and"
        " its submitter (ck_rule_versions_two_people): R-B version 1, R-C version 1",
    ]
    assert _state(before_0007) == (BEFORE, {}, {"policy_versions": 7, "rule_versions": 11})


def test_at_most_fifty_rows_are_named_for_each_rule(before_0007: Engine) -> None:
    _store(before_0007, {"policy_versions": [_policy(n, "draft") for n in range(1, 53)]})

    (line,) = _stopped(before_0007).splitlines()[1:]

    named = ", ".join(f"version {n}" for n in range(1, 51))
    assert line == (
        "- policy_versions: a named reviewer and a review time out of draft, and no review in draft"
        f" (ck_policy_versions_review): {named}, and 2 more"
    )


def test_the_command_line_says_why_the_upgrade_stopped_without_a_traceback(
    before_0007: Engine,
) -> None:
    _store(before_0007, {"policy_versions": [_policy(1, "active", reviewer=None)]})

    result = _upgrade_from_the_command_line()

    assert result.returncode == 1
    assert result.stderr.endswith(ONE_UNREVIEWED_POLICY + "\n")
    assert "Traceback" not in result.stderr
    assert _state(before_0007)[0] == BEFORE


def test_the_upgrade_stops_when_the_version_tables_stay_in_use(before_0007: Engine) -> None:
    """A transaction that has read rule versions keeps 0007 from locking them; after 10 seconds
    the upgrade stops instead of blocking decisions for as long as it waits."""
    with before_0007.connect() as reader, reader.begin():
        reader.execute(text("SELECT count(*) FROM rule_versions"))
        result = _upgrade_from_the_command_line()

    assert result.returncode == 1
    assert result.stderr.endswith(TABLES_IN_USE + "\n")
    assert "Traceback" not in result.stderr
    assert _state(before_0007)[0] == BEFORE
