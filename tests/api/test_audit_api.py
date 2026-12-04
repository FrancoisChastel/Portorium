from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from tests.support import (
    ADMIN,
    APPROVER,
    AUDITOR,
    AUTHOR,
    INTEGRATOR,
    VERIFIER,
    active_policy,
    active_rule,
    data,
    draft_rule,
    error,
    tampering,
)


def _workflow(client: TestClient) -> dict[str, Any]:
    """Create, submit, approve, pause: four audit entries for one rule."""
    rule = active_rule(client)
    path = f"/v1/rules/{rule['rule_id']}/versions/1/pause"
    assert client.post(path, json={"reason": "noise"}, headers=APPROVER).status_code == 200
    return rule


@pytest.mark.parametrize("headers", [AUDITOR, ADMIN], ids=["auditor", "risk_admin"])
def test_auditor_and_risk_admin_can_read_the_log(
    client: TestClient, headers: dict[str, str]
) -> None:
    rule = _workflow(client)

    response = client.get("/v1/audit", headers=headers)

    assert response.status_code == 200
    entries = data(response)
    assert [entry["seq"] for entry in entries] == [1, 2, 3, 4]
    assert [entry["action"] for entry in entries] == [
        "rule.created",
        "rule.submitted",
        "rule.approved",
        "rule.paused",
    ]
    assert [entry["actor"] for entry in entries] == [
        "author-ann",
        "author-ann",
        "approver-bo",
        "approver-bo",
    ]
    assert {entry["entity_id"] for entry in entries} == {rule["rule_id"]}
    assert entries[3]["details"]["reason"] == "noise"
    assert entries[1]["prev_hash"] == entries[0]["hash"]
    assert set(entries[0]) == {
        "seq",
        "occurred_at",
        "actor",
        "action",
        "entity_type",
        "entity_id",
        "details",
        "prev_hash",
        "hash",
    }
    assert response.json()["meta"] == {"next_after_seq": None}


@pytest.mark.parametrize(
    "headers",
    [AUTHOR, APPROVER, INTEGRATOR, VERIFIER],
    ids=["author", "approver", "integrator", "verifier"],
)
def test_other_roles_cannot_read_or_verify_the_log(
    client: TestClient, headers: dict[str, str]
) -> None:
    listing = client.get("/v1/audit", headers=headers)
    verification = client.get("/v1/audit/verify", headers=headers)

    assert (listing.status_code, verification.status_code) == (403, 403)
    assert error(listing)["code"] == "forbidden"


def test_log_is_filtered_by_entity_and_paged_with_a_cursor(client: TestClient) -> None:
    first = _workflow(client)
    second = draft_rule(client)
    active_policy(client)

    by_type = client.get("/v1/audit", params={"entity_type": "policy"}, headers=AUDITOR)
    by_entity = client.get(
        "/v1/audit",
        params={"entity_type": "rule", "entity_id": second["rule_id"]},
        headers=AUDITOR,
    )
    page_one = client.get("/v1/audit", params={"limit": 3}, headers=AUDITOR)
    cursor = page_one.json()["meta"]["next_after_seq"]
    page_two = client.get("/v1/audit", params={"limit": 3, "after_seq": cursor}, headers=AUDITOR)
    page_three = client.get("/v1/audit", params={"limit": 3, "after_seq": 6}, headers=AUDITOR)

    assert [entry["action"] for entry in data(by_type)] == ["policy.created", "policy.approved"]
    assert [entry["action"] for entry in data(by_entity)] == ["rule.created"]
    assert [entry["seq"] for entry in data(page_one)] == [1, 2, 3]
    assert cursor == 3
    assert [entry["seq"] for entry in data(page_two)] == [4, 5, 6]
    assert page_two.json()["meta"] == {"next_after_seq": 6}
    assert [entry["seq"] for entry in data(page_three)] == [7]
    assert page_three.json()["meta"] == {"next_after_seq": None}
    assert data(page_one)[0]["entity_id"] == first["rule_id"]


def test_limit_defaults_to_one_hundred_and_is_capped_at_five_hundred(
    client: TestClient, db: Session
) -> None:
    from portorium.audit import service

    for n in range(510):
        service.append(db, "loader", "rule.created", "rule", f"R-{n}", {})
    db.commit()

    default = client.get("/v1/audit", headers=AUDITOR)
    capped = client.get("/v1/audit", params={"limit": 5000}, headers=AUDITOR)
    invalid = client.get("/v1/audit", params={"limit": 0}, headers=AUDITOR)

    assert len(data(default)) == 100
    assert default.json()["meta"] == {"next_after_seq": 100}
    assert len(data(capped)) == 500
    assert capped.json()["meta"] == {"next_after_seq": 500}
    assert invalid.status_code == 422


def test_chain_is_valid_after_a_rule_workflow(client: TestClient) -> None:
    _workflow(client)

    response = client.get("/v1/audit/verify", headers=AUDITOR)

    assert response.status_code == 200
    assert data(response) == {"valid": True, "entries": 4, "first_invalid_seq": None}
    assert response.json()["meta"] is None


def test_chain_is_invalid_from_the_entry_that_was_altered(client: TestClient, db: Session) -> None:
    _workflow(client)
    with tampering(db):
        db.execute(update(AuditEntry).where(AuditEntry.seq == 3).values(actor="author-ann"))

    response = client.get("/v1/audit/verify", headers=ADMIN)

    assert data(response) == {"valid": False, "entries": 4, "first_invalid_seq": 3}


def test_chain_is_invalid_when_an_entry_was_removed(client: TestClient, db: Session) -> None:
    _workflow(client)
    with tampering(db):
        db.execute(delete(AuditEntry).where(AuditEntry.seq == 4))

    response = client.get("/v1/audit/verify", headers=AUDITOR)

    assert data(response) == {"valid": False, "entries": 3, "first_invalid_seq": 4}
