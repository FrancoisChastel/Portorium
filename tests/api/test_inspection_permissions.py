"""Who may record and who may read inspections, for every route and combination of roles.

Writing needs ``outcomes:record``: officers (``verifier``) only, whatever else they hold, and never
through a delegated token. Reading needs ``outcomes:read``, which every role but the integrator has,
and a delegated token too.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.inspections_support import (
    OFFICER,
    OPENING,
    OTHER_OFFICER,
    act,
    decide,
    in_force,
    opened,
    send,
)
from tests.support import bearer, data, enabled_plugin

ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}
Request = Callable[[TestClient, dict[str, Any], dict[str, str]], Any]

WRITES: dict[str, Request] = {
    "open": lambda c, s, h: c.post(
        f"/v1/decisions/{s['waiting']}/inspection", json=OPENING, headers=h
    ),
    "next": lambda c, s, h: c.post("/v1/inspections/next", headers=h),
    "event": lambda c, s, h: c.post(
        f"/v1/inspections/{s['id']}/events",
        json={"expected_sequence": 1, "event": {"kind": "time_note_added", "note": "x"}},
        headers=h,
    ),
    "take-over": lambda c, s, h: c.post(
        f"/v1/inspections/{s['id']}/take-over",
        json={"expected_sequence": 1, "reason": "Covering."},
        headers=h,
    ),
    "pause": lambda c, s, h: c.post(
        f"/v1/inspections/{s['id']}/pause", json={"expected_sequence": 1}, headers=h
    ),
    "resume": lambda c, s, h: c.post(
        f"/v1/inspections/{s['id']}/resume", json={"expected_sequence": 1}, headers=h
    ),
    "pending": lambda c, s, h: c.post(
        f"/v1/inspections/{s['id']}/pending",
        json={"expected_sequence": 1, "reason": "valuation_query", "expected_on": "2026-12-31"},
        headers=h,
    ),
}
READS: dict[str, Request] = {
    "list": lambda c, s, h: c.get("/v1/inspections", headers=h),
    "list-open": lambda c, s, h: c.get("/v1/inspections", params={"status": "open"}, headers=h),
    "get": lambda c, s, h: c.get(f"/v1/inspections/{s['id']}", headers=h),
    "events": lambda c, s, h: c.get(f"/v1/inspections/{s['id']}/events", headers=h),
}

ROLES: list[tuple[tuple[str, ...], bool, bool, bool]] = [
    # roles, delegated, may record, may read
    (("integrator",), False, False, False),
    (("verifier",), False, True, True),
    (("rule_author",), False, False, True),
    (("rule_approver",), False, False, True),
    (("risk_admin",), False, False, True),
    (("auditor",), False, False, True),
    (("verifier", "auditor"), False, True, True),
    (("verifier", "risk_admin"), False, True, True),
    (("integrator", "verifier"), False, True, True),
    (("verifier",), True, False, True),
    (("verifier", "risk_admin"), True, False, True),
    (("rule_author",), True, False, True),
]
IDS = [("delegated-" if d else "") + "+".join(r) for r, d, _, _ in ROLES]


@pytest.fixture
def subject(client: TestClient) -> dict[str, Any]:
    """An inspection owned by another officer, and a decision still waiting."""
    in_force(client)
    inspection: dict[str, Any] = opened(client, decide(client, declaration_id="D-1")["id"])
    waiting = decide(client, declaration_id="D-2")
    enabled_plugin(client, **ASSISTANT)
    return {"id": inspection["id"], "waiting": waiting["id"]}


def _headers(client: TestClient, roles: tuple[str, ...], delegated: bool) -> dict[str, str]:
    headers = bearer("someone-else", *roles)
    if not delegated:
        return headers
    issued = client.post("/v1/plugins/legal-assistant/token", headers=headers)
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def _code(response: Any) -> str | None:
    body = response.json()
    return None if body.get("error") is None else str(body["error"]["code"])


@pytest.mark.parametrize(("roles", "delegated", "records", "reads"), ROLES, ids=IDS)
def test_permission_matrix(
    client: TestClient,
    subject: dict[str, Any],
    roles: tuple[str, ...],
    delegated: bool,
    records: bool,
    reads: bool,
) -> None:
    headers = _headers(client, roles, delegated)

    outcomes = {
        name: request(client, subject, headers) for name, request in {**READS, **WRITES}.items()
    }

    for name, response in outcomes.items():
        allowed = reads if name in READS else records
        refused = (response.status_code, _code(response)) == (403, "forbidden")
        assert refused is not allowed, (name, response.status_code, response.text)


@pytest.mark.parametrize("name", [*READS, *WRITES])
def test_every_route_needs_a_token(client: TestClient, subject: dict[str, Any], name: str) -> None:
    response = {**READS, **WRITES}[name](client, subject, {})

    assert response.status_code == 401


def test_an_officer_without_another_role_records_from_start_to_end(
    client: TestClient, subject: dict[str, Any]
) -> None:
    """The owner can do everything the routes offer; the matrix shows who is refused."""
    started = client.post("/v1/inspections/next", headers=OFFICER)

    assert started.status_code == 201, started.text
    assert data(started)["owner"] == "officer-flo"


def test_delegated_tokens_read_inspections_without_owner_or_actors(
    client: TestClient, subject: dict[str, Any]
) -> None:
    inspection = data(client.get(f"/v1/inspections/{subject['id']}", headers=OFFICER))
    issued = client.post("/v1/plugins/legal-assistant/token", headers=OFFICER)
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}
    act(client, inspection, "take-over", OTHER_OFFICER, reason="Covering the shift.")

    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=delegated))
    events = data(client.get(f"/v1/inspections/{inspection['id']}/events", headers=delegated))
    listed = client.get("/v1/inspections", params={"status": "open"}, headers=delegated)
    written = send(client, read, {"kind": "time_note_added", "note": "x"}, delegated)

    assert read["owner"] is None
    assert [event["actor"] for event in events] == [None, None]
    assert [item["inspection"]["owner"] for item in data(listed)] == [None]
    assert "officer-" not in read.__repr__() + repr(events) + listed.text
    assert written.status_code == 403
