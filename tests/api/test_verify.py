from __future__ import annotations

import copy
import dataclasses
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from tests.conftest import FakePluginHosts
from tests.factories import comparison, declaration_payload, policy_payload
from tests.support import (
    ADMIN,
    APPROVER,
    AUDITOR,
    AUTHOR,
    INSPECTING_CONNECTOR,
    OTHER_ADMIN,
    active_policy,
    active_rule,
    data,
    enabled_plugin,
    error,
    make_settings,
    rule_payload,
    tampering,
)


def _decision(client: TestClient, **overrides: Any) -> dict[str, Any]:
    response = client.post(
        "/v1/decisions", json=declaration_payload(**overrides), headers=INSPECTING_CONNECTOR
    )
    assert response.status_code == 201, response.text
    created: dict[str, Any] = data(response)
    return created


def _verify(client: TestClient, decision_id: str) -> dict[str, Any]:
    response = client.post(f"/v1/decisions/{decision_id}/verify", headers=AUDITOR)
    assert response.status_code == 200, response.text
    verification: dict[str, Any] = data(response)
    return verification


def _fields(verification: dict[str, Any]) -> set[str]:
    return {difference["field"] for difference in verification["differences"]}


def _difference(verification: dict[str, Any], field: str) -> dict[str, Any]:
    found: list[dict[str, Any]] = [d for d in verification["differences"] if d["field"] == field]
    assert len(found) == 1, verification
    return found[0]


def _edit(db: Session, decision_id: str, **columns: Any) -> None:
    """Change a stored decision behind the API's back."""
    with tampering(db):
        decision = db.get(Decision, decision_id)
        assert decision is not None
        for column, value in columns.items():
            setattr(decision, column, value)


def _stored(db: Session, decision_id: str) -> Decision:
    decision = db.get(Decision, decision_id)
    assert decision is not None
    return decision


def _scenario(client: TestClient, plugin_hosts: FakePluginHosts) -> dict[str, Any]:
    """A decision that a rule hit, a signal and the random control group all took part in."""
    active_policy(
        client, random={"default_rate": 1.0, "channel": "orange", "control_type": "documentary"}
    )
    active_rule(client, channel="orange", control_type="scanner", mandatory=True, valid_until=None)
    enabled_plugin(client)
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": 0.83}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    return _decision(client)


def test_stored_decision_is_reproduced(client: TestClient, plugin_hosts: FakePluginHosts) -> None:
    decision = _scenario(client, plugin_hosts)

    verification = _verify(client, decision["id"])

    assert verification == {"status": "reproduced", "differences": []}
    assert (decision["channel"], decision["control_type"]) == ("red", "physical")


def test_verification_uses_the_stored_rules_signals_and_policy_not_todays(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    decision = _scenario(client, plugin_hosts)
    rule_id = decision["evaluated_rules"][0]["rule_id"]
    never = rule_payload(expression=comparison("hs.chapter", "equals", "01"))
    client.post(f"/v1/rules/{rule_id}/versions", json=never, headers=AUTHOR)
    client.post(f"/v1/rules/{rule_id}/versions/2/submit", headers=AUTHOR)
    client.post(f"/v1/rules/{rule_id}/versions/2/approve", headers=APPROVER)
    client.post(f"/v1/rules/{rule_id}/versions/2/retire", json={"reason": "x"}, headers=APPROVER)
    relaxed = policy_payload(signal_thresholds=[])
    version = data(client.post("/v1/policies", json=relaxed, headers=ADMIN))["version"]
    client.post(f"/v1/policies/{version}/approve", headers=OTHER_ADMIN)
    client.post("/v1/plugins/ml-scorer/disable", json={"reason": "drift"}, headers=ADMIN)
    plugin_hosts.requests.clear()

    verification = _verify(client, decision["id"])

    assert verification == {"status": "reproduced", "differences": []}
    assert plugin_hosts.requests == []


def test_decision_keeps_verifying_under_the_policy_version_it_was_taken_with(
    client: TestClient,
) -> None:
    active_policy(client)
    second = active_policy(
        client, random={"default_rate": 1.0, "channel": "red", "control_type": "physical"}
    )
    decision = _decision(client)
    third = active_policy(client)

    verification = _verify(client, decision["id"])
    later = _decision(client, declaration_id="D-LATER")

    assert (second["version"], third["version"]) == (2, 3)
    assert decision["policy_version"] == 2
    assert (decision["channel"], decision["control_type"]) == ("red", "physical")
    assert verification == {"status": "reproduced", "differences": []}
    assert (later["policy_version"], later["channel"]) == (3, "green")


def test_tampered_result_is_reported_as_a_mismatch(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    decision = _scenario(client, plugin_hosts)
    forged = copy.deepcopy(_stored(db, decision["id"]).result)
    forged["outcome"] = {"channel": "green", "control_type": "none"}
    _edit(db, decision["id"], result=forged)

    verification = _verify(client, decision["id"])

    assert verification["status"] == "mismatch"
    assert _difference(verification, "result.outcome") == {
        "field": "result.outcome",
        "stored": {"channel": "green", "control_type": "none"},
        "recomputed": {"channel": "red", "control_type": "physical"},
    }
    assert _fields(verification) == {
        "result.outcome",
        "audit.result_sha256",
        "index.decision_facts",
    }


@pytest.mark.parametrize(
    ("column", "forged", "genuine"),
    [
        ("channel", "green", "red"),
        ("control_type", "none", "physical"),
        ("baseline_channel", "green", "red"),
        ("baseline_control_type", "none", "physical"),
    ],
)
def test_edit_to_an_outcome_column_is_reported_by_replay_and_by_the_audit_record(
    client: TestClient,
    plugin_hosts: FakePluginHosts,
    db: Session,
    column: str,
    forged: str,
    genuine: str,
) -> None:
    decision = _scenario(client, plugin_hosts)
    _edit(db, decision["id"], **{column: forged})

    verification = _verify(client, decision["id"])

    assert verification["status"] == "mismatch"
    assert _difference(verification, column) == {
        "field": column,
        "stored": forged,
        "recomputed": genuine,
    }
    assert _fields(verification) == {column, f"audit.{column}"}


def test_tampered_signal_is_reported_as_a_mismatch(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    decision = _scenario(client, plugin_hosts)
    forged = copy.deepcopy(_stored(db, decision["id"]).result)
    forged["signals"] = {"ml-scorer.p_fraud": 0.01}
    _edit(db, decision["id"], result=forged)

    verification = _verify(client, decision["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) >= {"result.outcome", "channel", "audit.result_sha256"}


def test_tampered_declaration_snapshot_is_reported_as_a_mismatch(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    decision = _scenario(client, plugin_hosts)
    forged = copy.deepcopy(_stored(db, decision["id"]).declaration)
    forged["line_items"][0]["hs_code"] = "01012100"
    _edit(db, decision["id"], declaration=forged)

    verification = _verify(client, decision["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) >= {"result.rule_hits", "audit.declaration_sha256"}


def test_unreadable_snapshot_is_a_mismatch_not_a_crash(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    decision = _scenario(client, plugin_hosts)
    _edit(db, decision["id"], declaration={"declaration_id": "D-2026-000001"})

    verification = _verify(client, decision["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {"inputs", "audit.declaration_sha256"}


def test_reference_to_a_rule_or_policy_version_that_does_not_exist_is_a_mismatch(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    decision = _scenario(client, plugin_hosts)
    other = _decision(client, declaration_id="D-OTHER")
    _edit(db, decision["id"], evaluated_rules=[{"rule_id": "R-0000000000", "version": 9}])
    _edit(db, other["id"], policy_version=999)

    missing_rule = _verify(client, decision["id"])
    missing_policy = _verify(client, other["id"])

    assert missing_rule["status"] == "mismatch"
    assert "rule:R-0000000000@9" in _fields(missing_rule)
    assert missing_policy["status"] == "mismatch"
    assert _fields(missing_policy) >= {"policy", "audit.policy_version"}


def test_decision_taken_with_a_seed_that_is_no_longer_configured_cannot_be_verified(
    client: TestClient, app: FastAPI, plugin_hosts: FakePluginHosts
) -> None:
    decision = _scenario(client, plugin_hosts)
    rotated = make_settings(sampling_seed_id="seed-2027")
    app.state.context = dataclasses.replace(app.state.context, settings=rotated)

    verification = _verify(client, decision["id"])

    assert verification == {"status": "seed_unavailable", "differences": []}


def test_editing_the_seed_id_cannot_hide_a_tampered_decision(
    client: TestClient, plugin_hosts: FakePluginHosts, db: Session
) -> None:
    decision = _scenario(client, plugin_hosts)
    forged = copy.deepcopy(_stored(db, decision["id"]).result)
    forged["outcome"] = {"channel": "green", "control_type": "none"}
    _edit(db, decision["id"], result=forged, channel="green", seed_id="seed-of-last-year")

    verification = _verify(client, decision["id"])

    assert verification["status"] == "mismatch"
    assert _difference(verification, "audit.seed_id") == {
        "field": "audit.seed_id",
        "stored": "seed-of-last-year",
        "recomputed": "test-seed-1",
    }
    assert _fields(verification) >= {"audit.result_sha256", "audit.channel"}


def test_verifying_an_unknown_decision_is_not_found(client: TestClient) -> None:
    response = client.post(
        "/v1/decisions/00000000-0000-0000-0000-000000000000/verify", headers=AUDITOR
    )

    assert (response.status_code, error(response)["code"]) == (404, "not_found")
