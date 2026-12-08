"""Who may read and change the settings, and how the active settings meet the active policy."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.audit.service import digest
from tests.factories import settings_payload
from tests.support import (
    ADMIN,
    APPROVER,
    AUDITOR,
    AUTHOR,
    INTEGRATOR,
    OTHER_ADMIN,
    VERIFIER,
    active_policy,
    bearer,
    data,
    enabled_plugin,
    error,
)

ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


def _draft(client: TestClient, payload: dict[str, Any] | None = None) -> int:
    response = client.post("/v1/settings", json=payload or settings_payload(), headers=ADMIN)
    assert response.status_code == 201, response.text
    version: int = data(response)["version"]
    return version


def _active(client: TestClient, payload: dict[str, Any] | None = None) -> int:
    version = _draft(client, payload)
    response = client.post(f"/v1/settings/{version}/approve", headers=OTHER_ADMIN)
    assert response.status_code == 200, response.text
    return version


def _created_hash(client: TestClient, version: int) -> str:
    response = client.get(
        "/v1/audit", params={"entity_type": "settings", "entity_id": str(version)}, headers=ADMIN
    )
    sha256: str = data(response)[0]["details"]["document_sha256"]
    return sha256


# --- active settings and the policy ---------------------------------------------------


def test_active_settings_carry_their_hash_and_no_warnings_without_a_policy(
    client: TestClient,
) -> None:
    version = _active(client)

    active = data(client.get("/v1/settings/active", headers=VERIFIER))

    assert active["version"] == version
    assert active["document_sha256"] == digest(active["document"])
    assert active["document_sha256"] == _created_hash(client, version)
    assert (active["policy_version"], active["warnings"]) == (None, [])


def test_without_a_policy_the_active_settings_still_point_out_their_own_gaps(
    client: TestClient,
) -> None:
    payload = settings_payload()
    del payload["control_types"]["scanner"]
    _active(client, payload)

    active = data(client.get("/v1/settings/active", headers=VERIFIER))

    assert active["policy_version"] is None
    assert [(w["problem"], w["code"]) for w in active["warnings"]] == [
        ("no_configuration", "scanner")
    ]


def test_active_settings_that_cover_the_active_policy_have_no_warnings(
    client: TestClient,
) -> None:
    policy = active_policy(client)
    _active(client)

    active = data(client.get("/v1/settings/active", headers=VERIFIER))

    assert (active["policy_version"], active["warnings"]) == (policy["version"], [])


def test_active_settings_point_out_what_the_active_policy_does_not_share(
    client: TestClient,
) -> None:
    payload = settings_payload()
    del payload["control_types"]["scanner"]
    _active(client, payload)
    policy = active_policy(client, channels=["green", "yellow", "orange", "red"])

    active = data(client.get("/v1/settings/active", headers=VERIFIER))

    assert active["policy_version"] == policy["version"]
    assert active["warnings"] == [
        {
            "problem": "no_label",
            "kind": "channel",
            "code": "yellow",
            "message": "The policy's channel 'yellow' has no label.",
        },
        {
            "problem": "no_configuration",
            "kind": "control_type",
            "code": "scanner",
            "message": "The policy's control type 'scanner' has no sections and no checklist.",
        },
    ]


def test_warnings_are_only_given_with_the_active_settings(client: TestClient) -> None:
    version = _active(client)
    active_policy(client, channels=["green", "yellow", "orange", "red"])

    one = data(client.get(f"/v1/settings/{version}", headers=VERIFIER))

    assert "warnings" not in one
    assert one["document_sha256"] == digest(one["document"])


# --- permissions ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [VERIFIER, AUTHOR, APPROVER, ADMIN, AUDITOR],
    ids=["verifier", "rule_author", "rule_approver", "risk_admin", "auditor"],
)
def test_officers_analysts_and_auditors_can_read_settings(
    client: TestClient, headers: dict[str, str]
) -> None:
    version = _active(client)

    responses = [
        client.get("/v1/settings", headers=headers),
        client.get("/v1/settings/active", headers=headers),
        client.get(f"/v1/settings/{version}", headers=headers),
    ]

    assert [response.status_code for response in responses] == [200, 200, 200]


def test_integrator_cannot_read_or_write_settings(client: TestClient) -> None:
    version = _draft(client)

    responses = [
        client.get("/v1/settings", headers=INTEGRATOR),
        client.get("/v1/settings/active", headers=INTEGRATOR),
        client.get(f"/v1/settings/{version}", headers=INTEGRATOR),
        client.post("/v1/settings", json=settings_payload(), headers=INTEGRATOR),
        client.post(f"/v1/settings/{version}/approve", headers=INTEGRATOR),
        client.post(f"/v1/settings/{version}/reject", json={"comment": "x"}, headers=INTEGRATOR),
    ]

    assert [response.status_code for response in responses] == [403] * 6
    assert {error(response)["code"] for response in responses} == {"forbidden"}


@pytest.mark.parametrize(
    "headers",
    [VERIFIER, AUTHOR, APPROVER, AUDITOR],
    ids=["verifier", "rule_author", "rule_approver", "auditor"],
)
def test_only_a_risk_admin_can_write_approve_or_reject_settings(
    client: TestClient, headers: dict[str, str]
) -> None:
    version = _draft(client)

    responses = [
        client.post("/v1/settings", json=settings_payload(), headers=headers),
        client.post(f"/v1/settings/{version}/approve", headers=headers),
        client.post(f"/v1/settings/{version}/reject", json={"comment": "x"}, headers=headers),
    ]

    assert [response.status_code for response in responses] == [403] * 3
    assert data(client.get(f"/v1/settings/{version}", headers=ADMIN))["status"] == "draft"


def test_assistant_acting_for_an_officer_can_read_but_not_write_settings(
    client: TestClient,
) -> None:
    version = _active(client)
    draft = _draft(client)
    enabled_plugin(client, **ASSISTANT)
    issued = client.post("/v1/plugins/legal-assistant/token", headers=VERIFIER)
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}

    reads = [
        client.get("/v1/settings", headers=delegated),
        client.get("/v1/settings/active", headers=delegated),
        client.get(f"/v1/settings/{version}", headers=delegated),
    ]
    writes = [
        client.post("/v1/settings", json=settings_payload(), headers=delegated),
        client.post(f"/v1/settings/{draft}/approve", headers=delegated),
    ]

    assert [response.status_code for response in reads] == [200, 200, 200]
    assert data(reads[1])["version"] == version
    assert [response.status_code for response in writes] == [403, 403]


def test_assistant_acting_for_a_risk_admin_cannot_write_settings_either(
    client: TestClient,
) -> None:
    enabled_plugin(client, **ASSISTANT)
    issued = client.post("/v1/plugins/legal-assistant/token", headers=ADMIN)
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}

    response = client.post("/v1/settings", json=settings_payload(), headers=delegated)

    assert (response.status_code, error(response)["code"]) == (403, "forbidden")


def test_holding_both_admin_roles_does_not_get_around_separation_of_duties(
    client: TestClient,
) -> None:
    both = bearer("admin-cy", "risk_admin", "auditor")
    version = _draft(client)

    response = client.post(f"/v1/settings/{version}/approve", headers=both)

    assert error(response)["code"] == "separation_of_duties"
