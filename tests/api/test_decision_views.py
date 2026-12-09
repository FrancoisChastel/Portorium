"""What a decision response reveals depends on who asks.

A connector can submit any declaration it likes. If it also saw the rule
hits and the random draw, it could probe the rules and the control group.
An officer is told why a declaration is controlled, and no decision route
tells them whether the random control group selected it (ADR 0013). An account
that combines the officer role with one that may inspect is refused when it
authenticates; past that check, the officer view would still take precedence.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from portorium.auth.dependencies import current_principal
from portorium.auth.principal import Principal
from tests.factories import declaration_payload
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
    enabled_plugin,
)

SUMMARY = {
    "id",
    "declaration_id",
    "declaration_version",
    "channel",
    "control_type",
    "policy_version",
    "decided_at",
}
FULL_ONLY = {
    "declaration",
    "baseline_channel",
    "baseline_control_type",
    "result",
    "evaluated_rules",
    "plugin_calls",
    "seed_id",
    "engine_version",
    "requested_by",
}
FULL = SUMMARY | FULL_ONLY
INSTRUCTION = {
    "id",
    "declaration_id",
    "declaration_version",
    "decided_at",
    "channel",
    "control_type",
    "reasons",
    "services_unavailable",
}
READERS = [
    (("integrator",), SUMMARY),
    (("verifier",), INSTRUCTION),
    (("rule_author",), FULL),
    (("rule_approver",), FULL),
    (("risk_admin",), FULL),
    (("auditor",), FULL),
    (("integrator", "verifier"), INSTRUCTION),
    (("integrator", "auditor"), FULL),
]
"""Every role, and the combinations a connector's account may hold."""
CREATORS = [
    (("integrator",), SUMMARY),
    (("integrator", "verifier"), INSTRUCTION),
    (("integrator", "auditor"), FULL),
]
DELEGATORS = [
    (("verifier",), INSTRUCTION),
    (("rule_author",), FULL),
    (("rule_approver",), FULL),
    (("risk_admin",), FULL),
]
"""Users who may obtain a delegated token (``plugins:use``), and the view their token gets."""


def _name(roles: tuple[str, ...]) -> str:
    return "+".join(roles)


ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


@pytest.fixture
def decided(client: TestClient) -> dict[str, Any]:
    """A decision a rule fired on, as the connector that asked for it sees it."""
    active_policy(
        client, random={"default_rate": 1.0, "channel": "red", "control_type": "physical"}
    )
    active_rule(client)
    response = client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR)
    assert response.status_code == 201, response.text
    summary: dict[str, Any] = data(response)
    return summary


def test_connector_receives_the_outcome_and_nothing_about_how_it_was_reached(
    decided: dict[str, Any],
) -> None:
    assert set(decided) == SUMMARY
    assert (decided["declaration_id"], decided["declaration_version"]) == ("D-2026-000001", 1)
    assert (decided["channel"], decided["control_type"]) == ("red", "physical")
    assert decided["policy_version"] == 1


def test_connector_gets_the_same_summary_on_replay_by_id_and_in_the_list(
    client: TestClient, decided: dict[str, Any]
) -> None:
    replay = client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR)
    by_id = client.get(f"/v1/decisions/{decided['id']}", headers=INTEGRATOR)
    listing = client.get(
        "/v1/decisions", params={"declaration_id": "D-2026-000001"}, headers=INTEGRATOR
    )

    assert replay.status_code == 200
    assert data(replay) == decided
    assert data(by_id) == decided
    assert data(listing) == [decided]
    for response in (replay, by_id, listing):
        assert "rule_hits" not in response.text
        assert "draw" not in response.text
        assert "baseline" not in response.text


@pytest.mark.parametrize(
    "headers",
    [AUTHOR, APPROVER, ADMIN, AUDITOR],
    ids=["rule_author", "rule_approver", "risk_admin", "auditor"],
)
def test_roles_that_analyse_or_audit_controls_see_the_full_decision(
    client: TestClient, decided: dict[str, Any], headers: dict[str, str]
) -> None:
    by_id = data(client.get(f"/v1/decisions/{decided['id']}", headers=headers))
    (listed,) = data(
        client.get("/v1/decisions", params={"declaration_id": "D-2026-000001"}, headers=headers)
    )

    assert set(by_id) == FULL
    assert listed == by_id
    assert {key: by_id[key] for key in SUMMARY} == decided
    assert (by_id["baseline_channel"], by_id["baseline_control_type"]) == (
        "orange",
        "documentary",
    )
    assert by_id["result"]["random"]["selected"] is True
    assert len(by_id["result"]["rule_hits"]) == 1
    assert by_id["declaration"]["importer"]["name"] == "Acme Trading"


def test_officer_sees_the_raised_outcome_and_its_reason_but_not_what_the_rule_recommended(
    client: TestClient, decided: dict[str, Any]
) -> None:
    response = client.get(f"/v1/decisions/{decided['id']}", headers=VERIFIER)

    view = data(response)
    assert set(view) == INSTRUCTION
    assert (view["channel"], view["control_type"]) == ("red", "physical")
    (reason,) = view["reasons"]
    assert (reason["kind"], reason["title"]) == ("rule", "Footwear, chapter 64")
    assert "orange" not in response.text
    assert "documentary" not in response.text


@pytest.mark.parametrize(("roles", "view"), READERS, ids=[_name(r) for r, _ in READERS])
def test_reader_gets_one_view_by_id_and_in_the_list(
    client: TestClient, decided: dict[str, Any], roles: tuple[str, ...], view: set[str]
) -> None:
    headers = bearer("someone", *roles)

    by_id = client.get(f"/v1/decisions/{decided['id']}", headers=headers)
    listing = client.get(
        "/v1/decisions", params={"declaration_id": "D-2026-000001"}, headers=headers
    )

    assert set(data(by_id)) == view
    assert data(listing) == [data(by_id)]


@pytest.mark.parametrize(("roles", "view"), CREATORS, ids=[_name(r) for r, _ in CREATORS])
def test_caller_who_decides_gets_its_view_at_once_and_on_replay(
    client: TestClient, roles: tuple[str, ...], view: set[str]
) -> None:
    active_policy(client)
    headers = bearer("supervisor", *roles)

    created = client.post("/v1/decisions", json=declaration_payload(), headers=headers)
    replayed = client.post("/v1/decisions", json=declaration_payload(), headers=headers)

    assert (created.status_code, replayed.status_code) == (201, 200)
    assert set(data(created)) == view
    assert data(replayed) == data(created)


def _delegated(client: TestClient, user: dict[str, str]) -> dict[str, str]:
    issued = client.post("/v1/plugins/legal-assistant/token", headers=user)
    assert issued.status_code == 200, issued.text
    return {"Authorization": f"Bearer {data(issued)['token']}"}


@pytest.mark.parametrize(("roles", "view"), DELEGATORS, ids=[_name(r) for r, _ in DELEGATORS])
def test_assistant_acting_for_a_user_gets_that_users_view(
    client: TestClient, decided: dict[str, Any], roles: tuple[str, ...], view: set[str]
) -> None:
    enabled_plugin(client, **ASSISTANT)
    delegated = _delegated(client, bearer("someone", *roles))

    by_id = client.get(f"/v1/decisions/{decided['id']}", headers=delegated)
    listing = client.get(
        "/v1/decisions", params={"declaration_id": "D-2026-000001"}, headers=delegated
    )

    assert set(data(by_id)) == view
    assert data(listing) == [data(by_id)]


def test_plain_connector_cannot_obtain_a_delegated_token_to_widen_its_view(
    client: TestClient, decided: dict[str, Any]
) -> None:
    enabled_plugin(client, **ASSISTANT)

    refused = client.post("/v1/plugins/legal-assistant/token", headers=INTEGRATOR)

    assert refused.status_code == 403


@pytest.mark.parametrize("role", ["rule_author", "rule_approver", "risk_admin", "auditor"])
def test_officer_view_still_takes_precedence_past_authentication(
    app: FastAPI, client: TestClient, decided: dict[str, Any], role: str
) -> None:
    """Defence in depth: should a caller who is both an officer and allowed to inspect get past
    authentication, every decision route would still give them the officer view."""
    officer = Principal("officer", frozenset({"integrator", "verifier", role}))
    app.dependency_overrides[current_principal] = lambda: officer

    by_id = client.get(f"/v1/decisions/{decided['id']}")
    listing = client.get("/v1/decisions", params={"declaration_id": "D-2026-000001"})
    replayed = client.post("/v1/decisions", json=declaration_payload())

    assert set(data(by_id)) == INSTRUCTION
    assert data(listing) == [data(by_id)]
    assert data(replayed) == data(by_id)


def test_officer_still_may_not_verify_a_decision(
    client: TestClient, decided: dict[str, Any]
) -> None:
    response = client.post(f"/v1/decisions/{decided['id']}/verify", headers=VERIFIER)

    assert response.status_code == 403
