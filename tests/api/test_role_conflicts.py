"""An account may not hold the officer view with a role that reveals or shapes the draw (ADR 0014).

Such a token is refused on every route with ``403 role_conflict``, whichever issued it, rather
than accepted with a role dropped. The pairs are drawn from the role table and the rule is
restated here from the specification: ``decisions:instruct`` with any permission that creates a
decision, shows the full view, verifies, reads or changes rules or policies, or reads the audit
log.
"""

from __future__ import annotations

import logging
from itertools import combinations

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from portorium.auth.permissions import ROLE_PERMISSIONS, Permission, permissions_for
from portorium.decisions.sampler import uniform_draw
from tests.factories import SEED, declaration_payload, line
from tests.support import (
    AUDITOR,
    INTEGRATOR,
    active_policy,
    active_rule,
    bearer,
    data,
    enabled_plugin,
    error,
)

P = Permission
SPECIFIED = frozenset(
    {
        P.DECISIONS_CREATE,
        P.DECISIONS_INSPECT,
        P.DECISIONS_VERIFY,
        P.RULES_READ,
        P.RULES_WRITE,
        P.RULES_APPROVE,
        P.RULES_PAUSE,
        P.POLICIES_READ,
        P.POLICIES_WRITE,
        P.POLICIES_APPROVE,
        P.AUDIT_READ,
    }
)
ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}
ROUTES = {
    "decide": ("POST", "/v1/decisions"),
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


def test_the_conflicting_pairs_are_the_verifier_with_every_other_role() -> None:
    others = sorted(set(ROLE_PERMISSIONS) - {"verifier"})

    assert [(role, "verifier") for role in others] == CONFLICTING
    assert all("verifier" not in pair for pair in COMPATIBLE)


@pytest.mark.parametrize("pair", CONFLICTING, ids="+".join)
def test_an_account_with_conflicting_roles_is_refused_on_every_route(
    client: TestClient, pair: tuple[str, str]
) -> None:
    headers = bearer("officer-flo", *pair)

    responses = _requests(client, headers)

    _assert_refused(responses, pair, headers["Authorization"].removeprefix("Bearer "))


def test_a_role_that_is_not_in_the_table_is_not_named(client: TestClient) -> None:
    roles = ("verifier", "auditor", "superuser")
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


# --- an officer who may also decide -----------------------------------------------------

RATE = 0.3
OFFICER_CONNECTOR = bearer("officer-flo", "integrator", "verifier")
CLEAN = [line(hs_code="85171300", description="Phones")]
"""A line no rule fires on, so a decision for it is controlled only when the draw selects it."""


def _drawn(ids: list[str]) -> set[bool]:
    return {uniform_draw(SEED, one) < RATE for one in ids}


def test_an_officer_who_may_decide_cannot_learn_the_draw_from_made_up_declarations(
    client: TestClient,
) -> None:
    """Accepted, such an account read the officer view of declarations it made up, and one no
    rule fires on was controlled with no reason exactly when the draw selected its id."""
    active_policy(
        client, random={"default_rate": RATE, "channel": "red", "control_type": "physical"}
    )
    active_rule(client)
    ids = [f"D-2026-{n:06d}" for n in range(1, 41)]

    probes = [
        client.post(
            "/v1/decisions",
            json=declaration_payload(declaration_id=one, line_items=CLEAN),
            headers=OFFICER_CONNECTOR,
        )
        for one in ids
    ]

    assert _drawn(ids) == {True, False}
    assert {(probe.status_code, error(probe)["code"]) for probe in probes} == {
        (403, "role_conflict")
    }
    assert data(client.get("/v1/audit", params={"entity_type": "decision"}, headers=AUDITOR)) == []


def test_an_officer_who_may_decide_cannot_learn_a_real_declarations_draw_from_a_new_version(
    client: TestClient,
) -> None:
    """Accepted, such an account lodged a clean version 2 of a real declaration, whose draw is
    the same, and read from its officer view whether the first version was a random check."""
    random = {"default_rate": RATE, "channel": "orange", "control_type": "documentary"}
    active_policy(client, random=random)
    active_rule(client)
    ids = [f"D-2026-{n:06d}" for n in range(1, 13)]
    for one in ids:
        lodged = client.post(
            "/v1/decisions", json=declaration_payload(declaration_id=one), headers=INTEGRATOR
        )
        assert lodged.status_code == 201, lodged.text

    probes = [
        client.post(
            "/v1/decisions",
            json=declaration_payload(declaration_id=one, version=2, line_items=CLEAN),
            headers=OFFICER_CONNECTOR,
        )
        for one in ids
    ]

    assert _drawn(ids) == {True, False}
    assert {(probe.status_code, error(probe)["code"]) for probe in probes} == {
        (403, "role_conflict")
    }
    stored = [
        data(client.get("/v1/decisions", params={"declaration_id": one}, headers=INTEGRATOR))
        for one in ids
    ]
    assert {tuple(one["declaration_version"] for one in versions) for versions in stored} == {(1,)}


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


def test_a_refusal_is_one_access_log_warning_with_the_subject_and_roles_and_never_the_token(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """Alerts on refusals grouped by subject see these too."""
    headers = bearer("officer-flo", "verifier", "rule_approver")
    token = headers["Authorization"].removeprefix("Bearer ")

    with caplog.at_level(logging.WARNING):
        client.get("/v1/rules", headers=headers)

    (warning,) = [record.__dict__ for record in caplog.records]
    assert warning["msg"] == "access_denied"
    assert (warning["status"], warning["code"], warning["subject"]) == (
        403,
        "role_conflict",
        "officer-flo",
    )
    assert warning["roles"] == ["rule_approver", "verifier"]
    assert "rules:approve" in warning["permissions"]
    assert warning["delegated_plugin"] is None
    assert not any(token in repr(record.__dict__) for record in caplog.records)
