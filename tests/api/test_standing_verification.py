"""Verifying a decision held at its standing (ADR 0015).

Replay holds the engine's result at the stored standing. The standing itself is derived again from
the declaration's lower versions, for every decision an engine that holds stored (0.2.0.dev0 and
later) and for any result that has one; differences are named ``standing.*``. A decision stored by
0.1 was not held and is not checked.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.service import ENGINE_VERSION
from tests.standing_support import AMENDED_OUT, decided, fields, verify
from tests.support import active_policy, active_rule, make_settings, tampering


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


def _not_held(monkeypatch: pytest.MonkeyPatch) -> None:
    """A service that stores a version without holding it at its standing."""
    monkeypatch.setattr(
        "portorium.decisions.service.held",
        lambda session, declaration_id, version, result, policy: result,
    )


def test_a_version_an_engine_that_holds_stored_without_its_standing_is_a_mismatch(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    decided(client)
    _not_held(monkeypatch)
    second = decided(client, version=2, line_items=AMENDED_OUT)

    verification = verify(client, second["id"])

    assert (second["channel"], second["engine_version"]) == ("green", ENGINE_VERSION)
    assert "standing" not in second["result"]
    assert verification["status"] == "mismatch"
    assert fields(verification) == {
        "standing.since_version",
        "standing.channel",
        "standing.control_type",
        "standing.warnings",
    }
    assert {"field": "standing.channel", "stored": None, "recomputed": "red"} in verification[
        "differences"
    ]


def test_a_first_version_an_engine_that_holds_stored_has_nothing_to_derive(
    client: TestClient,
) -> None:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    first = decided(client)

    assert verify(client, first["id"]) == {"status": "reproduced", "differences": []}


@pytest.mark.parametrize("claimed", ["0.1.0", "not a version"], ids=["0.1", "unparseable"])
def test_an_engine_version_that_does_not_hold_skips_the_derivation_and_binding_reports_it(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, claimed: str
) -> None:
    """Decisions of 0.1 were not held. An engine version rewritten to look like one, or not to
    parse, is not believed: the audit entry binds the version the decision was stored with."""
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    decided(client)
    _not_held(monkeypatch)
    second = decided(client, version=2, line_items=AMENDED_OUT)
    with tampering(db):
        db.execute(
            update(Decision).where(Decision.id == second["id"]).values(engine_version=claimed)
        )

    verification = verify(client, second["id"])

    assert verification["status"] == "mismatch"
    assert "audit.engine_version" in fields(verification)
    assert not any(field.startswith("standing.") for field in fields(verification))


def test_a_rewritten_control_type_before_the_standing_is_reported_without_the_seed(
    app: FastAPI, client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    """The waiting list reads the column; the audit entry binds the result it repeats."""
    _, second = amended
    with tampering(db):
        db.execute(
            update(Decision)
            .where(Decision.id == second["id"])
            .values(unheld_control_type="physical")
        )
    app.state.context = dataclasses.replace(
        app.state.context, settings=make_settings(sampling_seed_id="seed-2027")
    )

    verification = verify(client, second["id"])

    assert verification == {
        "status": "mismatch",
        "differences": [
            {"field": "unheld_control_type", "stored": "physical", "recomputed": "none"}
        ],
    }
