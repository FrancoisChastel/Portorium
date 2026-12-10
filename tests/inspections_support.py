"""Helpers for the API tests of inspections."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.factories import declaration_payload, line, settings_payload, taxonomy_payload
from tests.support import (
    ADMIN,
    INTEGRATOR,
    OTHER_ADMIN,
    active_policy,
    active_rule,
    bearer,
    bearer_at,
    data,
)

OFFICER = bearer_at("NBO", "officer-flo", "verifier")
OTHER_OFFICER = bearer_at("NBO", "officer-gus", "verifier")
ELSEWHERE = bearer_at("MSA", "officer-hal", "verifier")
"""An officer whose token names another office."""
ANYWHERE = bearer("officer-ivy", "verifier")
"""An officer whose token names no office."""


def _approved(client: TestClient, route: str, document: dict[str, Any]) -> int:
    created = client.post(route, json=document, headers=ADMIN)
    assert created.status_code == 201, created.text
    version: int = data(created)["version"]
    approved = client.post(f"{route}/{version}/approve", headers=OTHER_ADMIN)
    assert approved.status_code == 200, approved.text
    return version


def active_taxonomy(client: TestClient, **overrides: Any) -> int:
    return _approved(client, "/v1/taxonomies", taxonomy_payload(**overrides))


def active_settings(client: TestClient, **overrides: Any) -> int:
    return _approved(client, "/v1/settings", settings_payload(**overrides))


def in_force(client: TestClient, **policy: Any) -> dict[str, Any]:
    """A policy, a rule that sends chapter 64 to orange/documentary, a taxonomy and settings."""
    active_policy(client, **policy)
    rule = active_rule(client)
    active_taxonomy(client)
    active_settings(client)
    return rule


def decide(client: TestClient, **overrides: Any) -> dict[str, Any]:
    """A decision on a declaration lodged at NBO; chapter 64 is controlled by ``in_force``."""
    payload = declaration_payload(**({"line_items": [line(1), line(2)]} | overrides))
    response = client.post("/v1/decisions", json=payload, headers=INTEGRATOR)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = data(response)
    return result


def uncontrolled(client: TestClient, declaration_id: str) -> dict[str, Any]:
    """A decision the default outcome gives: no control, nothing to inspect."""
    return decide(client, declaration_id=declaration_id, line_items=[line(1, hs_code="01012100")])


OPENING = {"reason": "supervisor_instruction"}
"""Why an officer opens a declaration directly rather than with "start next"."""


def opened(client: TestClient, decision_id: str, headers: dict[str, str] = OFFICER) -> Any:
    response = client.post(f"/v1/decisions/{decision_id}/inspection", json=OPENING, headers=headers)
    assert response.status_code == 201, response.text
    return data(response)


def send(
    client: TestClient,
    inspection: dict[str, Any],
    event: dict[str, Any],
    headers: dict[str, str] = OFFICER,
    sequence: int | None = None,
) -> Any:
    """Post ``event`` as a client that last saw ``inspection``."""
    seen = inspection["sequence"] if sequence is None else sequence
    return client.post(
        f"/v1/inspections/{inspection['id']}/events",
        json={"expected_sequence": seen, "event": event},
        headers=headers,
    )


def act(
    client: TestClient,
    inspection: dict[str, Any],
    action: str,
    headers: dict[str, str] = OFFICER,
    **body: Any,
) -> Any:
    """``pause``, ``resume``, ``pending`` or ``take-over``, as a client that last saw it."""
    return client.post(
        f"/v1/inspections/{inspection['id']}/{action}",
        json={"expected_sequence": inspection["sequence"], **body},
        headers=headers,
    )
