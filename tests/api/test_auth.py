from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from portorium.auth.keys import SERVICE_SUBJECT
from tests.conftest import FakePluginHosts
from tests.factories import (
    declaration_payload,
    policy_payload,
    settings_payload,
    taxonomy_payload,
)
from tests.support import (
    ADMIN,
    APPROVER,
    AUDITOR,
    AUTHOR,
    INTEGRATOR,
    VERIFIER,
    active_policy,
    active_rule,
    bearer,
    data,
    draft_rule,
    enabled_plugin,
    error,
    manifest_payload,
    rule_payload,
)

ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}
RULE = "/v1/rules/R-0000000000/versions/1"

# (method, path, body): one request per permission in the role table.
REQUESTS: dict[str, tuple[str, str, Any]] = {
    "decisions:create": ("POST", "/v1/decisions", declaration_payload()),
    "decisions:read": ("GET", "/v1/decisions?declaration_id=D-1", None),
    "decisions:verify": ("POST", "/v1/decisions/unknown/verify", None),
    "rules:read": ("GET", "/v1/rules", None),
    "rules:write": ("POST", "/v1/rules", rule_payload()),
    "rules:approve": ("POST", f"{RULE}/approve", None),
    "rules:pause": ("POST", f"{RULE}/pause", {"reason": "x"}),
    "policies:read": ("GET", "/v1/policies", None),
    "policies:write": ("POST", "/v1/policies", policy_payload()),
    "policies:approve": ("POST", "/v1/policies/1/approve", None),
    "plugins:read": ("GET", "/v1/plugins", None),
    "plugins:manage": ("POST", "/v1/plugins", manifest_payload()),
    "plugins:use": ("POST", "/v1/plugins/unknown/token", None),
    "audit:read": ("GET", "/v1/audit", None),
    "outcomes:read": ("GET", "/v1/taxonomies", None),
    "taxonomy:write": ("POST", "/v1/taxonomies", taxonomy_payload()),
    "taxonomy:approve": ("POST", "/v1/taxonomies/1/approve", None),
    "settings:read": ("GET", "/v1/settings", None),
    "settings:manage": ("POST", "/v1/settings", settings_payload()),
    "settings:approve": ("POST", "/v1/settings/1/approve", None),
}

GRANTED = {
    "integrator": {"decisions:create", "decisions:read"},
    "verifier": {
        "decisions:read",
        "plugins:read",
        "plugins:use",
        "outcomes:read",
        "settings:read",
    },
    "rule_author": {
        "rules:read",
        "rules:write",
        "policies:read",
        "decisions:read",
        "plugins:read",
        "plugins:use",
        "outcomes:read",
        "settings:read",
    },
    "rule_approver": {
        "rules:read",
        "rules:approve",
        "rules:pause",
        "policies:read",
        "decisions:read",
        "plugins:read",
        "plugins:use",
        "outcomes:read",
        "settings:read",
    },
    "risk_admin": {
        "rules:read",
        "rules:pause",
        "policies:read",
        "policies:write",
        "policies:approve",
        "plugins:read",
        "plugins:manage",
        "plugins:use",
        "decisions:read",
        "decisions:verify",
        "audit:read",
        "outcomes:read",
        "taxonomy:write",
        "taxonomy:approve",
        "settings:read",
        "settings:manage",
        "settings:approve",
    },
    "auditor": {
        "rules:read",
        "policies:read",
        "decisions:read",
        "decisions:verify",
        "plugins:read",
        "audit:read",
        "outcomes:read",
        "settings:read",
    },
}


def _send(client: TestClient, permission: str, headers: dict[str, str]) -> Any:
    method, path, body = REQUESTS[permission]
    return client.request(method, path, json=body, headers=headers)


def _is_forbidden(response: Any) -> bool:
    """Refused for lack of permission, as opposed to any other 4xx such as a missing resource."""
    return bool(response.status_code == 403 and response.json()["error"]["code"] == "forbidden")


@pytest.mark.parametrize("role", sorted(GRANTED))
def test_role_is_allowed_exactly_what_the_table_grants(client: TestClient, role: str) -> None:
    headers = bearer(f"someone-{role}", role)

    forbidden = {
        permission for permission in REQUESTS if _is_forbidden(_send(client, permission, headers))
    }

    assert forbidden == set(REQUESTS) - GRANTED[role]


@pytest.mark.parametrize(
    ("headers", "permission"),
    [
        (INTEGRATOR, "rules:read"),
        (VERIFIER, "decisions:create"),
        (AUTHOR, "rules:approve"),
        (APPROVER, "rules:write"),
        (ADMIN, "rules:approve"),
        (AUDITOR, "policies:write"),
    ],
    ids=["integrator", "verifier", "rule_author", "rule_approver", "risk_admin", "auditor"],
)
def test_each_role_is_denied_something_it_must_not_do(
    client: TestClient, headers: dict[str, str], permission: str
) -> None:
    response = _send(client, permission, headers)

    assert response.status_code == 403
    assert error(response) == {
        "code": "forbidden",
        "message": "You do not have permission to do this.",
        "details": None,
    }


def test_unknown_role_and_no_role_can_do_nothing(client: TestClient) -> None:
    for headers in (bearer("stranger", "superuser"), bearer("nobody")):
        statuses = {_send(client, permission, headers).status_code for permission in REQUESTS}
        assert statuses == {403}


def test_permission_is_checked_before_the_request_body(client: TestClient) -> None:
    response = client.post("/v1/rules", json={"nonsense": True}, headers=AUDITOR)

    assert response.status_code == 403


def test_approver_who_is_not_an_author_cannot_write_rules_and_author_cannot_pause(
    client: TestClient,
) -> None:
    rule = active_rule(client)
    path = f"/v1/rules/{rule['rule_id']}/versions/1"

    pause = client.post(f"{path}/pause", json={"reason": "x"}, headers=AUTHOR)
    retire = client.post(f"{path}/retire", json={"reason": "x"}, headers=ADMIN)
    paused_by_admin = client.post(f"{path}/pause", json={"reason": "x"}, headers=ADMIN)
    resume = client.post(f"{path}/resume", headers=ADMIN)

    assert (pause.status_code, retire.status_code) == (403, 403)
    assert paused_by_admin.status_code == 200
    assert resume.status_code == 403


# --- delegated and service tokens ----------------------------------------------------


def _delegated(client: TestClient, user: dict[str, str]) -> dict[str, str]:
    issued = client.post("/v1/plugins/legal-assistant/token", headers=user)
    assert issued.status_code == 200, issued.text
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def test_delegated_token_reads_what_the_user_may_read(client: TestClient) -> None:
    active_policy(client)
    rule = draft_rule(client)
    enabled_plugin(client, **ASSISTANT)
    decision = data(client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR))
    delegated = _delegated(client, AUTHOR)

    rules = client.get(f"/v1/rules/{rule['rule_id']}", headers=delegated)
    policy = client.get("/v1/policies/active", headers=delegated)
    stored = client.get(f"/v1/decisions/{decision['id']}", headers=delegated)

    assert (rules.status_code, policy.status_code, stored.status_code) == (200, 200, 200)


def test_delegated_token_is_read_only_whatever_the_users_roles(client: TestClient) -> None:
    enabled_plugin(client, **ASSISTANT)
    # Every role but the officer's, which no account may hold with the others.
    everything = bearer("power-user", *(set(GRANTED) - {"verifier"}))
    delegated = _delegated(client, everything)

    allowed = {
        permission
        for permission in REQUESTS
        if not _is_forbidden(_send(client, permission, delegated))
    }

    assert allowed == {
        "decisions:read",
        "rules:read",
        "policies:read",
        "outcomes:read",
        "settings:read",
    }


def test_delegated_token_never_exceeds_the_users_own_roles(client: TestClient) -> None:
    enabled_plugin(client, **ASSISTANT)
    delegated = _delegated(client, VERIFIER)

    assert client.get("/v1/decisions?declaration_id=D-1", headers=delegated).status_code == 200
    assert client.get("/v1/rules", headers=delegated).status_code == 403
    assert client.get("/v1/policies", headers=delegated).status_code == 403


def test_delegated_token_stops_working_when_the_plugin_is_disabled(client: TestClient) -> None:
    enabled_plugin(client, **ASSISTANT)
    delegated = _delegated(client, AUTHOR)
    assert client.get("/v1/rules", headers=delegated).status_code == 200

    client.post("/v1/plugins/legal-assistant/disable", json={"reason": "x"}, headers=ADMIN)
    response = client.get("/v1/rules", headers=delegated)

    assert response.status_code == 401
    assert error(response)["code"] == "unauthenticated"


def test_service_token_sent_to_a_plugin_is_rejected_by_the_api(
    client: TestClient, plugin_hosts: FakePluginHosts, app: FastAPI
) -> None:
    active_policy(client)
    enabled_plugin(client)
    answer = {"model_version": "m", "signals": [{"name": "p_fraud", "score": 0.1}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR)
    captured = plugin_hosts.requests[0].headers["Authorization"]
    forged_roles = app.state.context.keys.issue_token(
        SERVICE_SUBJECT, "ml-scorer", list(GRANTED), 60
    ).token

    replayed = {_send(client, p, {"Authorization": captured}).status_code for p in REQUESTS}
    with_roles = client.get("/v1/rules", headers={"Authorization": f"Bearer {forged_roles}"})

    assert replayed == {401}
    assert with_roles.status_code == 401
