"""Helpers for the API tests of signed reports."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.inspections_support import OFFICER, decide, in_force, opened, send
from tests.support import ADMIN, data, enabled_plugin

ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


def write(
    client: TestClient,
    inspection: dict[str, Any],
    event: dict[str, Any],
    headers: dict[str, str] = OFFICER,
) -> dict[str, Any]:
    """Send ``event`` and return the inspection as it now is."""
    response = send(client, inspection, event, headers)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = data(response)
    return result


def ready(
    client: TestClient, inspection: dict[str, Any], headers: dict[str, str] = OFFICER
) -> dict[str, Any]:
    """Answer every reason and say which control was performed: nothing else blocks."""
    for check in inspection["draft"]["reason_checks"]:
        answer = {"kind": "reason_checked", "reason": check["reason"], "answer": "confirmed"}
        inspection = write(client, inspection, answer, headers)
    performed = {
        "kind": "details_updated",
        "control_performed": inspection["decision"]["control_type"],
    }
    return write(client, inspection, performed, headers)


def sign(client: TestClient, inspection: dict[str, Any], headers: dict[str, str] = OFFICER) -> Any:
    return client.post(
        f"/v1/inspections/{inspection['id']}/sign",
        json={"expected_sequence": inspection["sequence"]},
        headers=headers,
    )


def signed(
    client: TestClient, inspection: dict[str, Any], headers: dict[str, str] = OFFICER
) -> dict[str, Any]:
    response = sign(client, inspection, headers)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = data(response)
    return result


def signed_report(client: TestClient, declaration_id: str = "D-2026-000001") -> dict[str, Any]:
    """With the policy, rule, taxonomy and settings of ``in_force`` already active: a report on
    a new controlled declaration, nothing found."""
    inspection = opened(client, decide(client, declaration_id=declaration_id)["id"])
    return signed(client, ready(client, inspection))


def revise(
    client: TestClient,
    report: dict[str, Any],
    headers: dict[str, str] = OFFICER,
    reason: str = "The laboratory result arrived.",
) -> Any:
    return client.post(
        f"/v1/reports/{report['id']}/revise", json={"reason": reason}, headers=headers
    )


def first_report(client: TestClient) -> dict[str, Any]:
    """Everything in force, and one signed report."""
    in_force(client)
    return signed_report(client)


def delegated_by(client: TestClient, headers: dict[str, str]) -> dict[str, str]:
    """A token the user of ``headers`` delegates to an assistant."""
    if client.get(f"/v1/plugins/{ASSISTANT['id']}", headers=ADMIN).status_code == 404:
        enabled_plugin(client, **ASSISTANT)
    issued = client.post(f"/v1/plugins/{ASSISTANT['id']}/token", headers=headers)
    return {"Authorization": f"Bearer {data(issued)['token']}"}
