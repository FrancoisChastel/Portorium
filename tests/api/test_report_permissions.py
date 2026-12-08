"""Who may sign, revise, read and verify reports, and read the intelligence list.

Signing and revising need ``outcomes:record`` (officers, never a delegated token); reading and
verifying need ``outcomes:read``. The intelligence list needs ``rules:read`` and is refused to
anyone holding ``decisions:instruct``: officers, whatever else they hold, and their delegated
tokens.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.inspections_support import decide, opened
from tests.reports_support import ASSISTANT, first_report, ready
from tests.support import bearer, data, enabled_plugin

Request = Callable[[TestClient, dict[str, Any], dict[str, str]], Any]

WRITES: dict[str, Request] = {
    "sign": lambda c, s, h: c.post(
        f"/v1/inspections/{s['open']['id']}/sign",
        json={"expected_sequence": s["open"]["sequence"]},
        headers=h,
    ),
    "revise": lambda c, s, h: c.post(
        f"/v1/reports/{s['report']['id']}/revise", json={"reason": "Corrected."}, headers=h
    ),
}
READS: dict[str, Request] = {
    "get": lambda c, s, h: c.get(f"/v1/reports/{s['report']['id']}", headers=h),
    "list": lambda c, s, h: c.get(
        "/v1/reports", params={"declaration_id": "D-2026-000001"}, headers=h
    ),
    "of-decision": lambda c, s, h: c.get(
        f"/v1/decisions/{s['report']['report']['header']['decision_id']}/reports", headers=h
    ),
    "verify": lambda c, s, h: c.post(f"/v1/reports/{s['report']['id']}/verify", headers=h),
}
INTELLIGENCE: Request = lambda c, s, h: c.get("/v1/intelligence", headers=h)  # noqa: E731

ROLES: list[tuple[tuple[str, ...], bool, bool, bool, bool]] = [
    # roles, delegated, may record, may read, may read intelligence
    (("integrator",), False, False, False, False),
    (("verifier",), False, True, True, False),
    (("rule_author",), False, False, True, True),
    (("rule_approver",), False, False, True, True),
    (("risk_admin",), False, False, True, True),
    (("auditor",), False, False, True, True),
    (("verifier", "auditor"), False, True, True, False),
    (("verifier", "risk_admin"), False, True, True, False),
    (("integrator", "verifier"), False, True, True, False),
    (("verifier",), True, False, True, False),
    (("verifier", "risk_admin"), True, False, True, False),
    (("rule_author",), True, False, True, True),
]
IDS = [("delegated-" if d else "") + "+".join(r) for r, d, *_ in ROLES]


@pytest.fixture
def subject(client: TestClient) -> dict[str, Any]:
    """A signed report, and an inspection ready to sign, both owned by ``officer-flo``."""
    report = first_report(client)
    inspection = ready(client, opened(client, decide(client, declaration_id="D-2")["id"]))
    enabled_plugin(client, **ASSISTANT)
    return {"report": report, "open": inspection}


def _headers(client: TestClient, roles: tuple[str, ...], delegated: bool) -> dict[str, str]:
    headers = bearer("someone-else", *roles)
    if not delegated:
        return headers
    issued = client.post(f"/v1/plugins/{ASSISTANT['id']}/token", headers=headers)
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def _forbidden(response: Any) -> bool:
    body = response.json()
    code = None if body.get("error") is None else body["error"]["code"]
    return (response.status_code, code) == (403, "forbidden")


@pytest.mark.parametrize(("roles", "delegated", "records", "reads", "analyses"), ROLES, ids=IDS)
def test_permission_matrix(
    client: TestClient,
    subject: dict[str, Any],
    roles: tuple[str, ...],
    delegated: bool,
    records: bool,
    reads: bool,
    analyses: bool,
) -> None:
    headers = _headers(client, roles, delegated)

    reads_out = {name: request(client, subject, headers) for name, request in READS.items()}
    writes_out = {name: request(client, subject, headers) for name, request in WRITES.items()}
    intelligence = INTELLIGENCE(client, subject, headers)

    for name, response in reads_out.items():
        assert _forbidden(response) is not reads, (name, response.text)
    for name, response in writes_out.items():
        assert _forbidden(response) is not records, (name, response.text)
    assert _forbidden(intelligence) is not analyses, intelligence.text


@pytest.mark.parametrize("name", [*READS, *WRITES, "intelligence"])
def test_every_route_needs_a_token(client: TestClient, subject: dict[str, Any], name: str) -> None:
    request = {**READS, **WRITES, "intelligence": INTELLIGENCE}[name]

    assert request(client, subject, {}).status_code == 401


def test_another_officer_may_revise_but_only_the_owner_signs(
    client: TestClient, subject: dict[str, Any]
) -> None:
    other = bearer("officer-gus", "verifier")

    revised = WRITES["revise"](client, subject, other)
    signed = WRITES["sign"](client, subject, other)

    assert revised.status_code == 201
    assert (signed.status_code, signed.json()["error"]["code"]) == (403, "not_owner")
