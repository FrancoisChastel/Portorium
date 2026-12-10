from __future__ import annotations

from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import DBAPIError

from portorium.audit import service as audit
from portorium.db import create_db_engine
from portorium.migrate import alembic_config, upgrade_to_head
from portorium.orm import Base
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON

postgres_only = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)


def _differences(engine: Engine) -> list[object]:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))


def test_migration_on_sqlite_produces_exactly_the_mapped_schema(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'portorium.db'}"

    upgrade_to_head(url)

    engine = create_db_engine(url)
    assert _differences(engine) == []
    tables = set(inspect(engine).get_table_names())
    assert tables == {*Base.metadata.tables, "alembic_version"}


def test_migration_seeds_the_chain_head(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'portorium.db'}"
    upgrade_to_head(url)

    with create_db_engine(url).connect() as connection:
        head = connection.execute(text("SELECT id, last_seq, last_hash FROM audit_head")).one()

    assert tuple(head) == (1, 0, audit.GENESIS_HASH)


def test_migration_can_be_rolled_back(tmp_path: Path) -> None:
    from alembic import command

    url = f"sqlite:///{tmp_path / 'portorium.db'}"
    upgrade_to_head(url)

    command.downgrade(alembic_config(url), "base")

    assert inspect(create_db_engine(url)).get_table_names() == ["alembic_version"]


def test_migration_reads_the_database_url_from_settings_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from alembic import command
    from alembic.config import Config

    from portorium.settings import get_settings
    from tests.support import settings_values

    url = f"sqlite:///{tmp_path / 'from-settings.db'}"
    for name, value in settings_values(database_url=url, plugin_allowed_hosts="").items():
        if value is not None:
            monkeypatch.setenv(f"PORTORIUM_{name.upper()}", str(value))
    get_settings.cache_clear()
    repository_root = Path(__file__).resolve().parents[2]

    try:
        command.upgrade(Config(repository_root / "alembic.ini"), "head")
    finally:
        get_settings.cache_clear()

    assert "decisions" in inspect(create_db_engine(url)).get_table_names()


@postgres_only
def test_migration_on_postgresql_produces_exactly_the_mapped_schema(engine: Engine) -> None:
    assert _differences(engine) == []


@postgres_only
def test_taxonomy_migration_can_be_rolled_back_and_applied_again_on_postgresql(
    engine: Engine,
) -> None:
    from alembic import command

    from tests.support import TEST_DATABASE_URL

    assert TEST_DATABASE_URL is not None
    function = "SELECT count(*) FROM pg_proc WHERE proname = 'portorium_protect_taxonomy_version'"
    triggers = (
        "SELECT count(*) FROM pg_trigger"
        " WHERE tgrelid = 'taxonomy_versions'::regclass AND NOT tgisinternal"
    )

    try:
        command.downgrade(alembic_config(TEST_DATABASE_URL), "0001")
        with engine.connect() as connection:
            rolled_back = (
                "taxonomy_versions" in inspect(connection).get_table_names(),
                connection.execute(text(function)).scalar_one(),
            )
    finally:
        upgrade_to_head(TEST_DATABASE_URL)

    with engine.connect() as connection:
        reapplied = (
            "taxonomy_versions" in inspect(connection).get_table_names(),
            connection.execute(text(function)).scalar_one(),
            connection.execute(text(triggers)).scalar_one(),
        )
    assert rolled_back == (False, 0)
    assert reapplied == (True, 1, 4)  # 0002's three, and 0003's guard on inserts
    assert _differences(engine) == []


@postgres_only
def test_settings_migration_can_be_rolled_back_and_applied_again_on_postgresql(
    engine: Engine,
) -> None:
    """0003 adds settings versions, and guards on how both settings and taxonomy versions
    are created; rolling it back leaves taxonomy versions as 0002 made them."""
    from alembic import command

    from tests.support import TEST_DATABASE_URL

    assert TEST_DATABASE_URL is not None
    functions = (
        "SELECT count(*) FROM pg_proc WHERE proname IN"
        " ('portorium_protect_settings_version', 'portorium_version_created_as_draft')"
    )

    triggers = text(
        "SELECT count(*) FROM pg_trigger"
        " WHERE tgrelid = CAST(:table AS regclass) AND NOT tgisinternal"
    )
    checks = text(
        "SELECT count(*) FROM pg_constraint"
        " WHERE conrelid = CAST(:table AS regclass) AND contype = 'c'"
    )

    def guards(table: str) -> tuple[int, int]:
        with engine.connect() as connection:
            return (
                connection.execute(triggers, {"table": table}).scalar_one(),
                connection.execute(checks, {"table": table}).scalar_one(),
            )

    def state() -> tuple[bool, int, tuple[int, int]]:
        with engine.connect() as connection:
            return (
                "settings_versions" in inspect(connection).get_table_names(),
                connection.execute(text(functions)).scalar_one(),
                guards("taxonomy_versions"),
            )

    try:
        command.downgrade(alembic_config(TEST_DATABASE_URL), "0002")
        rolled_back = state()
    finally:
        upgrade_to_head(TEST_DATABASE_URL)

    assert rolled_back == (False, 0, (3, 0))
    assert state() == (True, 2, (4, 3))
    assert guards("settings_versions") == (4, 3)
    assert _differences(engine) == []


_GUARDS = text(
    "SELECT (SELECT count(*) FROM pg_trigger"
    "        WHERE tgrelid = CAST(:table AS regclass) AND NOT tgisinternal),"
    " (SELECT count(*) FROM pg_constraint"
    "        WHERE conrelid = CAST(:table AS regclass) AND contype = 'c'),"
    " (SELECT count(*) FROM pg_constraint"
    "        WHERE conrelid = CAST(:table AS regclass) AND contype = 'c' AND NOT convalidated)"
)
"""A table's triggers, CHECK constraints, and CHECK constraints not validated."""


@postgres_only
def test_review_guards_migration_can_be_rolled_back_and_applied_again_on_postgresql(
    engine: Engine,
) -> None:
    """0007 adds guards to policy and rule versions; rolling it back leaves both tables as 0001
    made them, and 0003's shared function in place for taxonomy and settings versions."""
    from alembic import command

    from tests.support import TEST_DATABASE_URL

    assert TEST_DATABASE_URL is not None
    functions = text(
        "SELECT count(*) FROM pg_proc WHERE proname IN ('portorium_policy_version_lifecycle',"
        " 'portorium_rule_version_lifecycle', 'portorium_rule_version_created_as_draft')"
    )
    shared = text(
        "SELECT count(*) FROM pg_proc WHERE proname = 'portorium_version_created_as_draft'"
    )

    def state() -> tuple[int, int, tuple[int, ...], tuple[int, ...]]:
        with engine.connect() as connection:
            return (
                connection.execute(functions).scalar_one(),
                connection.execute(shared).scalar_one(),
                tuple(connection.execute(_GUARDS, {"table": "policy_versions"}).one()),
                tuple(connection.execute(_GUARDS, {"table": "rule_versions"}).one()),
            )

    try:
        command.downgrade(alembic_config(TEST_DATABASE_URL), "0006")
        rolled_back = state()
    finally:
        upgrade_to_head(TEST_DATABASE_URL)

    assert rolled_back == (0, 1, (3, 0, 0), (3, 1, 0))
    # Two triggers on each table; three checks on policies, four beside 0001's expiry on rules.
    assert state() == (3, 1, (5, 3, 0), (5, 5, 0))
    assert _differences(engine) == []


@postgres_only
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET actor = 'mallory'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ],
    ids=["update", "delete", "truncate"],
)
def test_postgresql_trigger_refuses_changes_to_the_audit_log(
    engine: Engine, statement: str
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO audit_log (seq, occurred_at, actor, action, entity_type, entity_id,"
                " details, prev_hash, hash) VALUES (1, now(), 'alice', 'rule.created', 'rule',"
                " 'R-1', '{}', :zeros, :zeros)"
            ),
            {"zeros": audit.GENESIS_HASH},
        )

    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(statement))

    with engine.connect() as connection:
        assert connection.execute(text("SELECT actor FROM audit_log")).scalar_one() == "alice"


@postgres_only
def test_inspection_migration_can_be_rolled_back_and_applied_again_on_postgresql(
    engine: Engine,
) -> None:
    from alembic import command

    from tests.support import TEST_DATABASE_URL

    assert TEST_DATABASE_URL is not None
    functions = (
        "SELECT count(*) FROM pg_proc WHERE proname IN ('portorium_inspection_created_open',"
        " 'portorium_protect_inspection', 'portorium_chain_inspection_event')"
    )
    triggers = text(
        "SELECT count(*) FROM pg_trigger"
        " WHERE tgrelid = CAST(:table AS regclass) AND NOT tgisinternal"
    )

    def state() -> tuple[bool, int]:
        with engine.connect() as connection:
            return (
                "inspections" in inspect(connection).get_table_names(),
                connection.execute(text(functions)).scalar_one(),
            )

    try:
        command.downgrade(alembic_config(TEST_DATABASE_URL), "0004")
        rolled_back = state()
    finally:
        upgrade_to_head(TEST_DATABASE_URL)

    with engine.connect() as connection:
        counts = [
            connection.execute(triggers, {"table": table}).scalar_one()
            for table in ("inspections", "inspection_events")
        ]
    assert rolled_back == (False, 0)
    assert state() == (True, 3)
    assert counts == [5, 3]  # 0005's four on inspections, and 0006's guard on signing
    assert _differences(engine) == []
