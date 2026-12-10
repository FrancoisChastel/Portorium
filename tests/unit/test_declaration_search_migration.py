"""Migration 0009 adds, on PostgreSQL, the index that serves a search of declarations by the start
of their identifier, in any case, and the index that finds a declaration amended to another
office where it now is."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, select, text

from portorium.decisions.orm import Decision
from portorium.declarations.reads import identifier_starts_with
from portorium.migrate import alembic_config, upgrade_to_head
from portorium.orm import Base
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, TEST_DATABASE_URL

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

INDEX = "ix_decisions_declaration_id_prefix"
HELD_INDEX = "ix_decisions_held_office"


def _indexes(engine: Engine) -> set[str]:
    return {str(index["name"]) for index in inspect(engine).get_indexes("decisions")}


@pytest.fixture
def before_0009(engine: Engine) -> Iterator[Engine]:
    """The database as 0008 left it; put back at head afterwards."""
    assert TEST_DATABASE_URL is not None
    command.downgrade(alembic_config(TEST_DATABASE_URL), "0008")
    try:
        yield engine
    finally:
        upgrade_to_head(TEST_DATABASE_URL)


def test_0009_can_be_rolled_back_and_applied_again(before_0009: Engine) -> None:
    assert TEST_DATABASE_URL is not None
    rolled_back = _indexes(before_0009)

    upgrade_to_head(TEST_DATABASE_URL)

    assert {INDEX, HELD_INDEX}.isdisjoint(rolled_back)
    assert {INDEX, HELD_INDEX} <= _indexes(before_0009)
    with before_0009.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert list(compare_metadata(context, Base.metadata)) == []


def test_a_search_by_the_start_of_an_identifier_can_use_the_index(engine: Engine) -> None:
    """A wildcard in the prefix is escaped, and the pattern stays one the index serves."""
    statement = select(Decision.declaration_id).where(identifier_starts_with("D-2026_0"))
    query = statement.compile(dialect=engine.dialect, compile_kwargs={"literal_binds": True})

    with engine.begin() as connection:
        connection.execute(text("SET LOCAL enable_seqscan = off"))
        plan = "\n".join(connection.exec_driver_sql(f"EXPLAIN {query}").scalars())

    assert INDEX in plan
