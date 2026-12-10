"""Migration 0008 adds ``standing_since_version`` to the decision facts and ``unheld_control_type``
to the decisions (ADR 0015).

Both columns are nullable and nothing is backfilled: facts stored before are index version 1, which
records no standing, and decisions stored before were not held. On PostgreSQL the upgrade waits at
most 10 seconds for the two tables, which every decision writes, and otherwise stops without
changing anything.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text

from portorium.migrate import alembic_config, upgrade_to_head
from portorium.orm import Base
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, TEST_DATABASE_URL, settings_values

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

BEFORE = "0007"
REPOSITORY = Path(__file__).resolve().parents[2]
TABLES_IN_USE = (
    "Migration 0008 stopped: decisions and decision_facts are in use by other transactions (no"
    " lock within 10s). Nothing was changed. Stop every instance of the service and run the"
    " upgrade again."
)


def _columns(engine: Engine) -> set[str]:
    tables = ("decisions", "decision_facts")
    return {column["name"] for table in tables for column in inspect(engine).get_columns(table)}


def _revision(engine: Engine) -> str:
    with engine.connect() as connection:
        revision: str = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()
        return revision


@pytest.fixture
def before_0008(engine: Engine) -> Iterator[Engine]:
    """The database as 0007 left it; put back at head afterwards."""
    assert TEST_DATABASE_URL is not None
    command.downgrade(alembic_config(TEST_DATABASE_URL), BEFORE)
    try:
        yield engine
    finally:
        upgrade_to_head(TEST_DATABASE_URL)


def test_0008_can_be_rolled_back_and_applied_again(before_0008: Engine) -> None:
    assert TEST_DATABASE_URL is not None
    rolled_back = _columns(before_0008)

    upgrade_to_head(TEST_DATABASE_URL)

    assert {"standing_since_version", "unheld_control_type"}.isdisjoint(rolled_back)
    assert {"standing_since_version", "unheld_control_type"} <= _columns(before_0008)
    with before_0008.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert list(compare_metadata(context, Base.metadata)) == []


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
        check=False,
        timeout=120,
    )


@pytest.mark.parametrize("table", ["decisions", "decision_facts"])
def test_the_upgrade_stops_when_a_decision_table_stays_in_use(
    before_0008: Engine, table: str
) -> None:
    """A transaction that has read either table keeps 0008 from locking it; after 10 seconds the
    upgrade stops instead of holding every decision behind it."""
    with before_0008.connect() as reader, reader.begin():
        reader.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
        result = _upgrade_from_the_command_line()

    assert result.returncode == 1
    assert result.stderr.endswith(TABLES_IN_USE + "\n")
    assert "Traceback" not in result.stderr
    assert _revision(before_0008) == BEFORE
    assert {"standing_since_version", "unheld_control_type"}.isdisjoint(_columns(before_0008))
