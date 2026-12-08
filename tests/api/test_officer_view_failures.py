"""An officer view that cannot be computed is refused, and the refusal leaves a trace.

The reasons are filtered by the decision's own policy version. Without a readable result and
policy there is nothing safe to show, so the request fails closed: the client gets the usual
internal-error envelope, and the log names the decision and its policy version.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.policy_orm import PolicyVersion
from tests.factories import declaration_payload
from tests.support import INTEGRATOR, VERIFIER, active_policy, data, error, tampering

LOGGER = "portorium.decisions.service"
INTERNAL = {"code": "internal_error", "message": "An unexpected error occurred.", "details": None}


def _remove_policy(db: Session, decision: dict[str, Any]) -> None:
    db.delete(db.get(PolicyVersion, decision["policy_version"]))


def _garble_result(db: Session, decision: dict[str, Any]) -> None:
    row = db.get(Decision, decision["id"])
    assert row is not None
    row.result = {"outcome": "not an outcome"}


def _garble_policy(db: Session, decision: dict[str, Any]) -> None:
    row = db.get(PolicyVersion, decision["policy_version"])
    assert row is not None
    row.document = {"channels": "not a list"}


BREAKAGES: dict[str, tuple[Callable[[Session, dict[str, Any]], None], str]] = {
    "policy-missing": (_remove_policy, "policy_missing"),
    "result-unreadable": (_garble_result, "inputs_unreadable"),
    "policy-unreadable": (_garble_policy, "inputs_unreadable"),
}


def _route(name: str, decision: dict[str, Any]) -> tuple[str, dict[str, str]]:
    if name == "get":
        return f"/v1/decisions/{decision['id']}", {}
    return "/v1/decisions", {"declaration_id": decision["declaration_id"]}


@pytest.mark.parametrize("route", ["get", "list"])
@pytest.mark.parametrize("breakage", sorted(BREAKAGES))
def test_officer_view_fails_closed_and_logs_the_decision_it_could_not_explain(
    client: TestClient,
    db: Session,
    caplog: pytest.LogCaptureFixture,
    breakage: str,
    route: str,
) -> None:
    active_policy(client)
    decision = data(client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR))
    damage, problem = BREAKAGES[breakage]
    with tampering(db):
        damage(db, decision)
    path, params = _route(route, decision)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        response = client.get(path, params=params, headers=VERIFIER)

    assert response.status_code == 500
    assert error(response) == INTERNAL
    assert decision["id"] not in response.text
    (record,) = [r for r in caplog.records if r.getMessage() == "decision_unexplainable"]
    assert record.levelname == "ERROR"
    assert record.__dict__["decision_id"] == decision["id"]
    assert record.__dict__["policy_version"] == decision["policy_version"]
    assert record.__dict__["problem"] == problem
