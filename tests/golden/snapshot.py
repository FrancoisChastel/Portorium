"""Write a database to JSON, and load it back, without going through the services.

A snapshot holds every row of every table, exactly as a release stored it. Loading one into a fresh
database and asking the current code to verify its decisions is how a later release proves that it
still reproduces what an earlier one decided.

A snapshot is loaded the way a release's database is upgraded: tables that did not exist then are
filled by the migration that created them. Today that is migration 0004, which backfills the
decision index from the stored decisions.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, Table, delete, select

from portorium.db import UTCDateTime
from portorium.orm import Base

GOLDEN_DIR = Path(__file__).parent
SNAPSHOT_GLOB = "v*.json"
MIGRATIONS_DIR = GOLDEN_DIR.parents[1] / "migrations" / "versions"
INDEX_MIGRATION = "0004_decision_index.py"


def index_migration() -> ModuleType:
    """Migration 0004, whose ``backfill`` indexes every stored decision."""
    spec = importlib.util.spec_from_file_location(
        "migration_0004", MIGRATIONS_DIR / INDEX_MIGRATION
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plain(value: object) -> object:
    return value.isoformat() if isinstance(value, datetime) else value


def dump_tables(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    """Every row of every mapped table, ordered by primary key so the file is stable."""
    tables: dict[str, list[dict[str, Any]]] = {}
    with engine.connect() as connection:
        for table in Base.metadata.sorted_tables:
            statement = select(table).order_by(*table.primary_key.columns)
            rows = connection.execute(statement).mappings()
            tables[table.name] = [
                {key: _plain(value) for key, value in row.items()} for row in rows
            ]
    return tables


def _typed(table: Table, row: dict[str, Any]) -> dict[str, Any]:
    """Turn the ISO strings of timestamp columns back into datetimes."""
    typed = dict(row)
    for column in table.columns:
        value = typed.get(column.name)
        if isinstance(column.type, UTCDateTime) and isinstance(value, str):
            typed[column.name] = datetime.fromisoformat(value)
    return typed


def load_tables(engine: Engine, tables: dict[str, list[dict[str, Any]]]) -> None:
    """Insert a snapshot into empty tables. The chain head is replaced, not added to. A snapshot
    taken before the decision index existed gets its index from the migration's backfill."""
    head = Base.metadata.tables["audit_head"]
    with engine.begin() as connection:
        connection.execute(delete(head))
        for table in Base.metadata.sorted_tables:
            rows = [_typed(table, row) for row in tables.get(table.name, [])]
            if rows:
                connection.execute(table.insert(), rows)
        if "decision_facts" not in tables:
            index_migration().backfill(connection)


def read_snapshot(path: Path) -> dict[str, Any]:
    snapshot: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return snapshot


def snapshot_paths() -> list[Path]:
    return sorted(GOLDEN_DIR.glob(SNAPSHOT_GLOB))
