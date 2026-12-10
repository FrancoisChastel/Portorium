from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.decisions import service
from portorium.decisions.orm import Decision
from tests.factories import comparison, declaration_payload, line
from tests.support import (
    APPROVER,
    AUDITOR,
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    data,
    error,
)

NEVER = comparison("hs.chapter", "equals", "01")
ALWAYS_SAMPLED = {"default_rate": 1.0, "channel": "orange", "control_type": "documentary"}


def _sha256(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _decide(client: TestClient, **overrides: Any) -> Any:
    return client.post(
        "/v1/decisions", json=declaration_payload(**overrides), headers=INSPECTING_CONNECTOR
    )


# --- creation ------------------------------------------------------------------------


def test_decision_is_refused_while_no_policy_is_active(client: TestClient) -> None:
    response = _decide(client)

    assert response.status_code == 409
    assert error(response)["code"] == "no_active_policy"


def test_declaration_that_nothing_flags_gets_the_default_outcome(client: TestClient) -> None:
    policy = active_policy(client)

    response = _decide(client)

    assert response.status_code == 201
    body = response.json()
    assert (body["error"], body["meta"]) == (None, None)
    decision = body["data"]
    assert set(decision) == {
        "id",
        "declaration_id",
        "declaration_version",
        "declaration",
        "policy_version",
        "channel",
        "control_type",
        "baseline_channel",
        "baseline_control_type",
        "result",
        "evaluated_rules",
        "plugin_calls",
        "seed_id",
        "engine_version",
        "decided_at",
        "requested_by",
    }
    assert (decision["declaration_id"], decision["declaration_version"]) == ("D-2026-000001", 1)
    assert (decision["channel"], decision["control_type"]) == ("green", "none")
    assert (decision["baseline_channel"], decision["baseline_control_type"]) == ("green", "none")
    assert decision["policy_version"] == policy["version"]
    assert (decision["seed_id"], decision["requested_by"]) == ("test-seed-1", "connector-1")
    assert decision["engine_version"] == "0.2.0.dev0"
    assert decision["result"]["basis"] == {"layer": "default", "rule_ids": [], "signals": []}
    assert decision["result"]["outcome"] == {"channel": "green", "control_type": "none"}
    assert decision["declaration"]["importer"]["id"] == "IMP-1"
    assert (decision["evaluated_rules"], decision["plugin_calls"]) == ([], [])


def test_rule_hit_decides_the_channel_and_every_evaluated_rule_is_recorded(
    client: TestClient,
) -> None:
    active_policy(client)
    firing = active_rule(client, channel="orange", control_type="scanner")
    silent = active_rule(client, expression=NEVER, channel="red", control_type="physical")
    paused = active_rule(client, channel="red", control_type="physical")
    client.post(
        f"/v1/rules/{paused['rule_id']}/versions/1/pause", json={"reason": "x"}, headers=APPROVER
    )

    decision = data(_decide(client))

    assert (decision["channel"], decision["control_type"]) == ("orange", "scanner")
    assert decision["result"]["basis"]["rule_ids"] == [firing["rule_id"]]
    (hit,) = decision["result"]["rule_hits"]
    assert hit["triggers"] == [
        {"field": "hs.chapter", "op": "equals", "expected": "64", "actual": "64"}
    ]
    evaluated = sorted(
        [
            {"rule_id": firing["rule_id"], "version": 1},
            {"rule_id": silent["rule_id"], "version": 1},
        ],
        key=lambda rule: str(rule["rule_id"]),
    )
    assert decision["evaluated_rules"] == evaluated


def test_random_control_group_raises_the_outcome_and_keeps_the_baseline(
    client: TestClient,
) -> None:
    active_policy(client, random=ALWAYS_SAMPLED)

    decision = data(_decide(client))

    assert (decision["channel"], decision["control_type"]) == ("orange", "documentary")
    assert (decision["baseline_channel"], decision["baseline_control_type"]) == ("green", "none")
    assert decision["result"]["random"]["selected"] is True
    assert decision["result"]["random"]["segment"] == "NBO:import"


def test_malformed_declaration_is_refused(client: TestClient) -> None:
    active_policy(client)

    response = _decide(client, line_items=[], currency="shillings")

    assert response.status_code == 422
    paths = {item["path"] for item in error(response)["details"]}
    assert paths == {"body.line_items", "body.currency"}
    assert "shillings" not in response.text


def test_decision_and_its_audit_entry_are_stored_together(client: TestClient, db: Session) -> None:
    active_policy(client)

    decision = data(_decide(client))

    entry = db.execute(
        select(AuditEntry).where(AuditEntry.action == "decision.created")
    ).scalar_one()
    assert (entry.entity_type, entry.entity_id, entry.actor) == (
        "decision",
        decision["id"],
        "connector-1",
    )
    assert entry.details["declaration_id"] == "D-2026-000001"
    assert entry.details["channel"] == "green"
    assert "importer" not in json.dumps(entry.details)
    stored = db.get(Decision, decision["id"])
    assert stored is not None
    assert entry.details["declaration_sha256"] == _sha256(stored.declaration)
    assert entry.details["result_sha256"] == _sha256(stored.result)


# --- idempotency ---------------------------------------------------------------------


def test_same_declaration_version_returns_the_stored_decision(client: TestClient) -> None:
    active_policy(client)
    first = _decide(client)

    again = _decide(client)

    assert (first.status_code, again.status_code) == (201, 200)
    assert data(again) == data(first)


def test_equal_content_written_differently_is_the_same_declaration(client: TestClient) -> None:
    active_policy(client)
    first = _decide(client)
    respelled = declaration_payload(
        registered_at="2026-06-15T12:30:00+03:00",
        fob_value=9000.0,
        cif_value="10000.00",
        line_items=[line(customs_value=10000.0, gross_weight_kg="500.0")],
    )

    again = client.post("/v1/decisions", json=respelled, headers=INSPECTING_CONNECTOR)

    assert again.status_code == 200
    assert data(again)["id"] == data(first)["id"]
    assert data(again)["declaration"]["line_items"][0]["customs_value"] == "10000"


def test_different_content_under_the_same_version_is_a_conflict(client: TestClient) -> None:
    active_policy(client)
    _decide(client)

    response = _decide(client, line_items=[line(customs_value="9999")])

    assert response.status_code == 409
    assert error(response)["code"] == "declaration_conflict"


def test_amendment_with_a_higher_version_gets_its_own_decision(client: TestClient) -> None:
    active_policy(client)
    first = data(_decide(client))

    amended = _decide(client, version=2, line_items=[line(customs_value="9999")])

    assert amended.status_code == 201
    assert data(amended)["id"] != first["id"]
    assert data(amended)["declaration_version"] == 2
    assert data(amended)["result"]["random"]["draw"] == first["result"]["random"]["draw"]


def test_replay_needs_an_active_policy_like_any_decision(client: TestClient, db: Session) -> None:
    from portorium.decisions.policy_orm import PolicyVersion

    active_policy(client)
    _decide(client)
    db.query(PolicyVersion).update({"status": "superseded"})
    db.commit()

    assert error(_decide(client))["code"] == "no_active_policy"


@pytest.mark.parametrize(
    ("overrides", "expected_status"),
    [({}, 200), ({"line_items": [line(customs_value="1")]}, 409)],
    ids=["same-content", "different-content"],
)
def test_losing_a_race_on_the_unique_constraint_resolves_to_the_winners_decision(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    overrides: dict[str, Any],
    expected_status: int,
) -> None:
    active_policy(client)
    winner = data(_decide(client))
    real_find = service.find_decision
    calls = {"n": 0}

    def find_after_the_other_request_committed(*args: Any) -> Decision | None:
        """Neither look-up before the insert sees the winner (before the plugins, and under the
        chain's lock), so the unique constraint is what stops the second decision."""
        calls["n"] += 1
        return None if calls["n"] <= 2 else real_find(*args)

    monkeypatch.setattr(service, "find_decision", find_after_the_other_request_committed)

    response = _decide(client, **overrides)

    assert response.status_code == expected_status
    if expected_status == 200:
        assert data(response)["id"] == winner["id"]
    else:
        assert error(response)["code"] == "declaration_conflict"
    assert len(db.execute(select(Decision)).all()) == 1
    created = select(AuditEntry).where(AuditEntry.action == "decision.created")
    assert len(db.execute(created).all()) == 1


# --- reading -------------------------------------------------------------------------


def test_decision_is_read_by_id(client: TestClient) -> None:
    active_policy(client)
    created = data(_decide(client))

    found = client.get(f"/v1/decisions/{created['id']}", headers=AUDITOR)
    missing = client.get("/v1/decisions/00000000-0000-0000-0000-000000000000", headers=AUDITOR)

    assert data(found) == created
    assert (missing.status_code, error(missing)["code"]) == (404, "not_found")


def test_decisions_of_a_declaration_are_listed_newest_first(client: TestClient) -> None:
    active_policy(client)
    for version in (1, 2, 3):
        _decide(client, version=version)
    _decide(client, declaration_id="D-OTHER")

    listing = client.get(
        "/v1/decisions", params={"declaration_id": "D-2026-000001"}, headers=AUDITOR
    )
    limited = client.get(
        "/v1/decisions", params={"declaration_id": "D-2026-000001", "limit": 2}, headers=AUDITOR
    )
    unknown = client.get("/v1/decisions", params={"declaration_id": "D-NONE"}, headers=AUDITOR)

    assert [d["declaration_version"] for d in data(listing)] == [3, 2, 1]
    assert [d["declaration_version"] for d in data(limited)] == [3, 2]
    assert data(unknown) == []


def test_listing_needs_a_declaration_id_and_caps_the_limit(client: TestClient) -> None:
    without = client.get("/v1/decisions", headers=AUDITOR)
    too_many = client.get(
        "/v1/decisions", params={"declaration_id": "D-1", "limit": 101}, headers=AUDITOR
    )

    assert (without.status_code, too_many.status_code) == (422, 422)
