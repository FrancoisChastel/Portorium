"""Verifying a decision held at its standing (ADR 0015).

Replay holds the engine's result at the stored standing. When the stored result has a standing, it
is also derived again from the declaration's lower versions; differences are named
``standing.*``.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from tests.standing_support import AMENDED_OUT, decided, fields, verify
from tests.support import active_policy, active_rule, tampering


@pytest.fixture
def amended(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    return decided(client), decided(client, version=2, line_items=AMENDED_OUT)


def test_a_held_decision_is_reproduced(
    client: TestClient, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    for decision in amended:
        assert verify(client, decision["id"]) == {"status": "reproduced", "differences": []}


def test_a_standing_changed_in_the_stored_result_is_a_standing_difference(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    _, second = amended
    with tampering(db):
        stored = db.get(Decision, second["id"])
        assert stored is not None
        standing = stored.result["standing"] | {"since_version": 7, "channel": "orange"}
        stored.result = stored.result | {"standing": standing}

    verification = verify(client, second["id"])

    assert verification["status"] == "mismatch"
    assert {"standing.since_version", "standing.channel"} <= fields(verification)
    assert {
        "field": "standing.channel",
        "stored": "orange",
        "recomputed": "red",
    } in verification["differences"]


def test_a_lower_version_changed_afterwards_is_a_standing_difference_of_the_higher(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    first, second = amended
    with tampering(db):
        stored = db.get(Decision, first["id"])
        assert stored is not None
        stored.channel, stored.control_type = "orange", "documentary"

    verification = verify(client, second["id"])

    assert verification["status"] == "mismatch"
    assert fields(verification) == {"standing.channel", "standing.control_type"}


def test_a_standing_whose_lower_versions_cannot_be_read_is_reported(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    first, second = amended
    with tampering(db):
        stored = db.get(Decision, first["id"])
        assert stored is not None
        stored.channel = "Not a code"

    verification = verify(client, second["id"])

    assert "standing.inputs" in fields(verification)


def test_a_stored_standing_whose_code_the_policy_lacks_is_a_mismatch_not_an_error(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    _, second = amended
    result = copy.deepcopy(second["result"])
    result["standing"]["channel"] = "bogus"
    with tampering(db):
        db.execute(update(Decision).where(Decision.id == second["id"]).values(result=result))

    verification = verify(client, second["id"])

    assert verification["status"] == "mismatch"
    assert {"inputs", "standing.channel", "audit.result_sha256"} <= fields(verification)
    assert {"field": "standing.channel", "stored": "bogus", "recomputed": "red"} in verification[
        "differences"
    ]
