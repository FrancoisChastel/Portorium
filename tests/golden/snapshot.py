"""Write a database to JSON, and load it back, without going through the services.

A snapshot holds every row of every table, exactly as a release stored it. Loading one into a fresh
database and asking the current code to verify its decisions is how a later release proves that it
still reproduces what an earlier one decided.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, Table, delete, select

from portorium.db import UTCDateTime
from portorium.orm import Base

GOLDEN_DIR = Path(__file__).parent
SNAPSHOT_GLOB = "v*.json"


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
    """Insert a snapshot into empty tables. The chain head is replaced, not added to."""
    head = Base.metadata.tables["audit_head"]
    with engine.begin() as connection:
        connection.execute(delete(head))
        for table in Base.metadata.sorted_tables:
            rows = [_typed(table, row) for row in tables.get(table.name, [])]
            if rows:
                connection.execute(table.insert(), rows)


def read_snapshot(path: Path) -> dict[str, Any]:
    snapshot: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return snapshot


def snapshot_paths() -> list[Path]:
    return sorted(GOLDEN_DIR.glob(SNAPSHOT_GLOB))
