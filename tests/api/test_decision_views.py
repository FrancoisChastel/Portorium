"""What a decision response reveals depends on who asks.

A connector can submit any declaration it likes. If it also saw the rule
hits and the random draw, it could probe the rules and the control group.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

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
    [VERIFIER, AUTHOR, APPROVER, ADMIN, AUDITOR],
    ids=["verifier", "rule_author", "rule_approver", "risk_admin", "auditor"],
)
def test_roles_that_handle_controls_see_the_full_decision(
    client: TestClient, decided: dict[str, Any], headers: dict[str, str]
) -> None:
    by_id = data(client.get(f"/v1/decisions/{decided['id']}", headers=headers))
    (listed,) = data(
        client.get("/v1/decisions", params={"declaration_id": "D-2026-000001"}, headers=headers)
    )

    assert set(by_id) == SUMMARY | FULL_ONLY
    assert listed == by_id
    assert {key: by_id[key] for key in SUMMARY} == decided
    assert (by_id["baseline_channel"], by_id["baseline_control_type"]) == (
        "orange",
        "documentary",
    )
    assert by_id["result"]["random"]["selected"] is True
    assert len(by_id["result"]["rule_hits"]) == 1
    assert by_id["declaration"]["importer"]["name"] == "Acme Trading"


def test_caller_who_may_both_decide_and_inspect_gets_the_full_view_at_once(
    client: TestClient,
) -> None:
    active_policy(client)
    both = bearer("supervisor", "integrator", "verifier")

    response = client.post("/v1/decisions", json=declaration_payload(), headers=both)

    assert response.status_code == 201
    assert set(data(response)) == SUMMARY | FULL_ONLY


def _delegated(client: TestClient, user: dict[str, str]) -> dict[str, str]:
    issued = client.post("/v1/plugins/legal-assistant/token", headers=user)
    assert issued.status_code == 200, issued.text
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def test_assistant_acting_for_a_verifier_sees_the_full_decision(
    client: TestClient, decided: dict[str, Any]
) -> None:
    enabled_plugin(client, **ASSISTANT)
    delegated = _delegated(client, VERIFIER)

    view = data(client.get(f"/v1/decisions/{decided['id']}", headers=delegated))

    assert set(view) == SUMMARY | FULL_ONLY


def test_plain_connector_cannot_obtain_a_delegated_token_to_widen_its_view(
    client: TestClient, decided: dict[str, Any]
) -> None:
    enabled_plugin(client, **ASSISTANT)

    refused = client.post("/v1/plugins/legal-assistant/token", headers=INTEGRATOR)

    assert refused.status_code == 403
