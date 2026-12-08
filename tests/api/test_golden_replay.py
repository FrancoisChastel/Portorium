"""Decisions stored by earlier releases must still verify as ``reproduced``.

Each ``tests/golden/v*.json`` holds every row a release stored while running
``tests/golden/capture.py``. Loading one into an empty database and verifying its decisions with
today's code catches any change to the engine, the rule evaluator or the stored result format that
would make a past decision unverifiable, before it ships.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import build_app
from tests.golden.snapshot import load_tables, read_snapshot, snapshot_paths
from tests.support import AUDITOR, data, make_settings


def _cases() -> Iterator[Any]:
    for path in snapshot_paths():
        snapshot = read_snapshot(path)
        for decision in snapshot["decisions"]:
            name = f"v{snapshot['engine_version']}:{decision['scenario']}"
            yield pytest.param(path, decision["id"], id=name)


@contextmanager
def _loaded_client(path: Path) -> Iterator[TestClient]:
    snapshot = read_snapshot(path)
    settings = make_settings(
        sampling_seed=snapshot["sampling_seed"], sampling_seed_id=snapshot["sampling_seed_id"]
    )
    app = build_app(settings)
    load_tables(app.state.engine, snapshot["tables"])
    with TestClient(app) as client:
        yield client


def test_there_is_a_snapshot_for_every_released_engine() -> None:
    versions = [read_snapshot(path)["engine_version"] for path in snapshot_paths()]

    assert "0.1.0" in versions


@pytest.mark.parametrize(("path", "decision_id"), list(_cases()))
def test_decision_stored_by_an_earlier_release_is_reproduced(path: Path, decision_id: str) -> None:
    with _loaded_client(path) as client:
        response = client.post(f"/v1/decisions/{decision_id}/verify", headers=AUDITOR)

    assert response.status_code == 200, response.text
    assert data(response) == {"status": "reproduced", "differences": []}


@pytest.mark.parametrize("path", snapshot_paths(), ids=lambda path: path.stem)
def test_audit_chain_stored_by_an_earlier_release_is_intact(path: Path) -> None:
    entries = len(read_snapshot(path)["tables"]["audit_log"])

    with _loaded_client(path) as client:
        response = client.get("/v1/audit/verify", headers=AUDITOR)

    assert data(response) == {"valid": True, "entries": entries, "first_invalid_seq": None}
