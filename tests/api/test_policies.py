from __future__ import annotations

from fastapi.testclient import TestClient

from tests.factories import policy_payload
from tests.support import (
    ADMIN,
    AUDITOR,
    OTHER_ADMIN,
    active_policy,
    active_rule,
    data,
    error,
)


def _draft(client: TestClient) -> int:
    response = client.post("/v1/policies", json=policy_payload(), headers=ADMIN)
    assert response.status_code == 201, response.text
    version: int = data(response)["version"]
    return version


def test_creating_a_policy_stores_a_draft(client: TestClient) -> None:
    response = client.post("/v1/policies", json=policy_payload(), headers=ADMIN)

    assert response.status_code == 201
    policy = data(response)
    assert (policy["version"], policy["status"], policy["created_by"]) == (1, "draft", "admin-cy")
    assert policy["document"]["channels"] == ["green", "orange", "red"]
    assert policy["document"]["random"]["segment_by"] == ["office", "flow"]


def test_inconsistent_policy_document_is_refused(client: TestClient) -> None:
    bad_random = {"default_rate": 0.1, "channel": "green", "control_type": "none"}
    responses = [
        client.post("/v1/policies", json=policy_payload(channels=["green"]), headers=ADMIN),
        client.post("/v1/policies", json=policy_payload(random=bad_random), headers=ADMIN),
        client.post("/v1/policies", json=policy_payload(extra=1), headers=ADMIN),
    ]

    assert [response.status_code for response in responses] == [422] * 3
    assert error(responses[0])["code"] == "invalid_request"


def test_approval_by_someone_else_activates_and_supersedes_the_previous_policy(
    client: TestClient,
) -> None:
    first = active_policy(client)
    second = _draft(client)

    response = client.post(
        f"/v1/policies/{second}/approve", json={"comment": "agreed"}, headers=OTHER_ADMIN
    )

    assert response.status_code == 200
    approved = data(response)
    assert (approved["status"], approved["reviewed_by"]) == ("active", "admin-di")
    assert approved["review_comment"] == "agreed"
    previous = data(client.get(f"/v1/policies/{first['version']}", headers=AUDITOR))
    assert previous["status"] == "superseded"
    assert data(client.get("/v1/policies/active", headers=AUDITOR))["version"] == second


def test_author_cannot_approve_their_own_policy(client: TestClient) -> None:
    version = _draft(client)

    response = client.post(f"/v1/policies/{version}/approve", headers=ADMIN)

    assert response.status_code == 403
    assert error(response)["code"] == "separation_of_duties"
    assert data(client.get(f"/v1/policies/{version}", headers=ADMIN))["status"] == "draft"


def test_approval_is_refused_while_a_published_rule_uses_undefined_vocabulary(
    client: TestClient,
) -> None:
    rule = active_rule(client, channel="red", control_type="scanner")
    narrow = policy_payload(
        channels=["green", "orange"],
        control_types=["none", "documentary"],
        signal_thresholds=[],
    )
    version = data(client.post("/v1/policies", json=narrow, headers=ADMIN))["version"]

    response = client.post(f"/v1/policies/{version}/approve", headers=OTHER_ADMIN)

    assert response.status_code == 409
    problem = error(response)
    assert problem["code"] == "conflict"
    assert problem["details"] == {
        "rules": [
            {
                "rule_id": rule["rule_id"],
                "version": 1,
                "channel": "red",
                "control_type": "scanner",
            }
        ]
    }


def test_rejection_needs_a_comment_and_is_final(client: TestClient) -> None:
    version = _draft(client)

    without = client.post(f"/v1/policies/{version}/reject", json={}, headers=OTHER_ADMIN)
    response = client.post(
        f"/v1/policies/{version}/reject", json={"comment": "rates too low"}, headers=OTHER_ADMIN
    )
    approval = client.post(f"/v1/policies/{version}/approve", headers=OTHER_ADMIN)
    again = client.post(
        f"/v1/policies/{version}/reject", json={"comment": "again"}, headers=OTHER_ADMIN
    )

    assert without.status_code == 422
    assert (response.status_code, data(response)["status"]) == (200, "rejected")
    assert data(response)["review_comment"] == "rates too low"
    assert (approval.status_code, again.status_code) == (409, 409)


def test_reading_policies(client: TestClient) -> None:
    none_active = client.get("/v1/policies/active", headers=AUDITOR)
    first = active_policy(client)
    second = _draft(client)

    listing = client.get("/v1/policies", headers=AUDITOR)
    missing = client.get("/v1/policies/99", headers=AUDITOR)

    assert (none_active.status_code, error(none_active)["code"]) == (404, "not_found")
    assert [p["version"] for p in data(listing)] == [second, first["version"]]
    assert listing.json()["meta"] == {"total": 2, "limit": 50, "offset": 0}
    assert missing.status_code == 404
    assert client.post("/v1/policies/99/approve", headers=OTHER_ADMIN).status_code == 404
