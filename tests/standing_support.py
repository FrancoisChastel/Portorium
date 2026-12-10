"""Shared by the tests of a standing control (ADR 0015)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi.testclient import TestClient

from tests.factories import declaration_payload, line
from tests.support import AUDITOR, INSPECTING_CONNECTOR, data

AMENDED_OUT = [line(hs_code="61091000", description="Cotton T-shirts")]
"""Chapter 61: out of the footwear rule, and out of the footwear segment."""
FOOTWEAR_DRAWN = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow", "hs_chapter"],
    "rates": {"NBO:import:64": 1.0},
    "channel": "orange",
    "control_type": "documentary",
}


def decide(client: TestClient, version: int = 1, **overrides: Any) -> httpx.Response:
    payload = declaration_payload(version=version, **overrides)
    response: httpx.Response = client.post(
        "/v1/decisions", json=payload, headers=INSPECTING_CONNECTOR
    )
    return response


def decided(client: TestClient, version: int = 1, **overrides: Any) -> dict[str, Any]:
    response = decide(client, version, **overrides)
    assert response.status_code == 201, response.text
    decision: dict[str, Any] = data(response)
    return decision


def outcome(decision: dict[str, Any]) -> tuple[str, str]:
    return decision["channel"], decision["control_type"]


def verify(client: TestClient, decision_id: str) -> dict[str, Any]:
    response = client.post(f"/v1/decisions/{decision_id}/verify", headers=AUDITOR)
    assert response.status_code == 200, response.text
    verification: dict[str, Any] = data(response)
    return verification


def fields(verification: dict[str, Any]) -> set[str]:
    return {difference["field"] for difference in verification["differences"]}
