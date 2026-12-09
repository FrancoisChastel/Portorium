"""An account may not hold the officer view with a role that reveals the random draw (ADR 0013).

Such a token is refused on every route with ``403 role_conflict``, whichever issued it, rather
than accepted with a role dropped. The pairs are drawn from the role table and the rule is
restated here from the specification: ``decisions:instruct`` with any of ``rules:read``,
``policies:read``, ``audit:read`` or ``decisions:verify``.
"""

from __future__ import annotations

import logging
from itertools import combinations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from portorium.auth.permissions import ROLE_PERMISSIONS, Permission, permissions_for
from tests.support import bearer, data, enabled_plugin, error

P = Permission
SPECIFIED = frozenset({P.RULES_READ, P.POLICIES_READ, P.AUDIT_READ, P.DECISIONS_VERIFY})
ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}
ROUTES = {
    "list decisions": ("GET", "/v1/decisions?declaration_id=D-1"),
    "verify a decision": ("POST", "/v1/decisions/unknown/verify"),
    "list rules": ("GET", "/v1/rules"),
    "active policy": ("GET", "/v1/policies/active"),
    "audit log": ("GET", "/v1/audit"),
    "inspections": ("GET", "/v1/inspections"),
    "reports": ("GET", "/v1/reports?declaration_id=D-1"),
    "intelligence": ("GET", "/v1/intelligence"),
    "settings": ("GET", "/v1/settings"),
    "plugins": ("GET", "/v1/plugins"),
    "delegated token": ("POST", f"/v1/plugins/{ASSISTANT['id']}/token"),
}
"""A route of every feature, whatever permission it needs and whether or not its resource exists:
the token is refused before any of that is looked at."""


def _conflict(roles: tuple[str, ...]) -> frozenset[Permission]:
    granted = permissions_for(roles)
    if P.DECISIONS_INSTRUCT not in granted or not granted & SPECIFIED:
        return frozenset()
    return (granted & SPECIFIED) | {P.DECISIONS_INSTRUCT}


PAIRS = list(combinations(sorted(ROLE_PERMISSIONS), 2))
CONFLICTING = [pair for pair in PAIRS if _conflict(pair)]
COMPATIBLE = [pair for pair in PAIRS if not _conflict(pair)]


def _requests(client: TestClient, headers: dict[str, str]) -> dict[str, httpx.Response]:
    return {
        name: client.request(method, path, headers=headers)
        for name, (method, path) in ROUTES.items()
    }


def _assert_refused(
    responses: dict[str, httpx.Response], named: tuple[str, ...], token: str
) -> None:
    """Every response refuses the token, naming the roles ``named`` and their conflict."""
    expected = sorted(_conflict(named))
    for name, response in responses.items():
        assert response.status_code == 403, (name, response.text)
        refusal = error(response)
        assert refusal["code"] == "role_conflict", name
        assert refusal["details"] == {"roles": sorted(named), "permissions": expected}
        assert all(permission in refusal["message"] for permission in expected)
        assert token not in response.text


def test_the_conflicting_pairs_are_the_verifier_with_each_role_that_reads_the_draw() -> None:
    readers = ("auditor", "risk_admin", "rule_approver", "rule_author")

    assert [(role, "verifier") for role in readers] == CONFLICTING
    assert len(COMPATIBLE) == len(PAIRS) - len(readers)


@pytest.mark.parametrize("pair", CONFLICTING, ids="+".join)
def test_an_account_with_conflicting_roles_is_refused_on_every_route(
    client: TestClient, pair: tuple[str, str]
) -> None:
    headers = bearer("officer-flo", *pair)

    responses = _requests(client, headers)

    _assert_refused(responses, pair, headers["Authorization"].removeprefix("Bearer "))


def test_a_role_that_is_not_in_conflict_is_not_named(client: TestClient) -> None:
    roles = ("integrator", "verifier", "auditor", "superuser")
    headers = bearer("officer-flo", *roles)

    responses = _requests(client, headers)

    _assert_refused(
        responses, ("auditor", "verifier"), headers["Authorization"].removeprefix("Bearer ")
    )


@pytest.mark.parametrize("pair", COMPATIBLE, ids="+".join)
def test_roles_that_do_not_conflict_may_be_held_together(
    client: TestClient, pair: tuple[str, str]
) -> None:
    responses = _requests(client, bearer("someone", *pair))

    errors = [response.json()["error"] for response in responses.values()]
    assert not [one for one in errors if one is not None and one["code"] == "role_conflict"]
    assert data(responses["list decisions"]) == []


def test_combined_roles_keep_every_permission_of_each(client: TestClient) -> None:
    author_and_approver = bearer("ann", "rule_author", "rule_approver")
    auditor_and_admin = bearer("eve", "auditor", "risk_admin")

    assert client.get("/v1/rules", headers=author_and_approver).status_code == 200
    assert client.get("/v1/audit", headers=auditor_and_admin).status_code == 200
    assert client.get("/v1/plugins", headers=auditor_and_admin).status_code == 200


# --- delegated tokens ----------------------------------------------------------------


@pytest.mark.parametrize("pair", CONFLICTING, ids="+".join)
def test_a_token_delegated_before_the_roles_were_refused_is_refused_too(
    app: FastAPI, client: TestClient, pair: tuple[str, str]
) -> None:
    """The core no longer delegates such a token, but one issued before the upgrade lives until
    it expires."""
    enabled_plugin(client, **ASSISTANT)
    token = app.state.context.keys.issue_token("officer-flo", ASSISTANT["id"], pair, 300).token

    responses = _requests(client, {"Authorization": f"Bearer {token}"})

    _assert_refused(responses, pair, token)


def test_an_account_with_conflicting_roles_obtains_no_delegated_token(client: TestClient) -> None:
    enabled_plugin(client, **ASSISTANT)

    refused = client.post(
        f"/v1/plugins/{ASSISTANT['id']}/token", headers=bearer("flo", "verifier", "auditor")
    )
    issued = client.post(f"/v1/plugins/{ASSISTANT['id']}/token", headers=bearer("flo", "verifier"))
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}

    assert error(refused)["code"] == "role_conflict"
    assert data(client.get("/v1/decisions?declaration_id=D-1", headers=delegated)) == []


# --- what is logged ------------------------------------------------------------------


def test_a_refusal_is_logged_with_the_subject_and_roles_and_never_the_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    headers = bearer("officer-flo", "verifier", "rule_approver")
    token = headers["Authorization"].removeprefix("Bearer ")

    with caplog.at_level(logging.WARNING):
        client.get("/v1/rules", headers=headers)

    (conflict,) = [record for record in caplog.records if record.getMessage() == "role_conflict"]
    assert (conflict.__dict__["subject"], conflict.__dict__["roles"]) == (
        "officer-flo",
        ["rule_approver", "verifier"],
    )
    assert "access_denied" in [record.getMessage() for record in caplog.records]
    assert not any(token in repr(record.__dict__) for record in caplog.records)
