from __future__ import annotations

from typing import Any

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakePluginHosts
from tests.factories import declaration_payload
from tests.support import (
    ADMIN,
    INSPECTING_CONNECTOR,
    PUBLIC_URL,
    VERIFIER,
    active_policy,
    data,
    enabled_plugin,
)


def _decide(client: TestClient, **overrides: Any) -> Any:
    return client.post(
        "/v1/decisions", json=declaration_payload(**overrides), headers=INSPECTING_CONNECTOR
    )


def _scorer(score: float) -> Any:
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": score}]}
    return lambda request: httpx.Response(200, json=answer)


def test_signal_above_the_policy_threshold_decides_the_channel(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    plugin_hosts.handlers["ml-scorer.test"] = _scorer(0.83)

    response = _decide(client)

    decision = data(response)
    assert (decision["channel"], decision["control_type"]) == ("red", "physical")
    assert decision["result"]["basis"] == {
        "layer": "signals",
        "rule_ids": [],
        "signals": ["ml-scorer.p_fraud"],
    }
    assert decision["result"]["signals"] == {"ml-scorer.p_fraud": 0.83}
    assert decision["result"]["unavailable_signals"] == []
    (call,) = decision["plugin_calls"]
    assert (call["plugin_id"], call["plugin_version"]) == ("ml-scorer", "1.2.0")
    assert (call["status"], call["model_version"], call["error"]) == ("ok", "xgb-7", None)


def test_core_presents_a_service_token_bound_to_the_plugin(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    plugin_hosts.handlers["ml-scorer.test"] = _scorer(0.1)

    _decide(client)

    (request,) = plugin_hosts.requests
    token = request.headers["Authorization"].removeprefix("Bearer ")
    jwk = client.get("/.well-known/jwks.json").json()["keys"][0]
    claims = jwt.decode(
        token,
        jwt.PyJWK.from_dict(jwk).key,
        algorithms=["RS256"],
        audience="ml-scorer",
        issuer=PUBLIC_URL,
    )
    assert (claims["sub"], claims["roles"]) == ("portorium-core", [])
    assert claims["exp"] - claims["iat"] == 60
    assert request.url.path == "/v1/signals"


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


@pytest.mark.parametrize(
    ("handler", "status"),
    [
        (_timeout, "timeout"),
        (lambda request: httpx.Response(500, text="stack trace"), "error"),
        (lambda request: httpx.Response(200, json={"signals": "nope"}), "invalid_response"),
    ],
    ids=["timeout", "error", "invalid-response"],
)
def test_failing_plugin_never_fails_the_decision(
    client: TestClient, plugin_hosts: FakePluginHosts, handler: Any, status: str
) -> None:
    active_policy(client)
    enabled_plugin(client)
    plugin_hosts.handlers["ml-scorer.test"] = handler

    response = _decide(client)

    assert response.status_code == 201
    decision = data(response)
    assert (decision["channel"], decision["control_type"]) == ("green", "none")
    assert decision["plugin_calls"][0]["status"] == status
    assert decision["result"]["signals"] == {}
    assert decision["result"]["unavailable_signals"] == ["ml-scorer.p_fraud"]
    assert "stack trace" not in response.text


def test_undeclared_signal_is_dropped_and_noted_on_the_decision(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    answer = {
        "model_version": "xgb-7",
        "signals": [{"name": "p_fraud", "score": 0.2}, {"name": "p_other", "score": 1.0}],
    }
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)

    decision = data(_decide(client))

    assert decision["result"]["signals"] == {"ml-scorer.p_fraud": 0.2}
    assert decision["plugin_calls"][0]["dropped_signals"] == ["p_other"]
    assert decision["plugin_calls"][0]["status"] == "ok"


def test_disabled_plugins_and_assistants_are_not_called(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    client.post("/v1/plugins/ml-scorer/disable", json={"reason": "drift"}, headers=ADMIN)
    enabled_plugin(
        client, id="legal-assistant", kind="assistant", signals=[], base_url="http://legal.test"
    )

    decision = data(_decide(client))

    assert plugin_hosts.requests == []
    assert decision["plugin_calls"] == []
    assert decision["result"]["unavailable_signals"] == ["ml-scorer.p_fraud"]


def test_proposed_findings_are_stored_with_the_call_and_the_decision_still_verifies(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    """Proposals live in the plugin-call record, outside the result: replay, the binding (which
    hashes the calls), the index and the officer view all accept a decision that has some."""
    active_policy(client)
    enabled_plugin(client)
    proposal = {"type": "VAL.001", "prefill": {"found_value": "15000"}, "line_no": 1}
    answer = {
        "model_version": "xgb-7",
        "signals": [{"name": "p_fraud", "score": 0.5}],
        "proposed_findings": [proposal],
    }
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)

    decision = data(_decide(client))

    (call,) = decision["plugin_calls"]
    assert call["proposed_findings"] == [
        proposal | {"confidence": None, "rationale": ""},
    ]
    assert decision["result"] == decision["result"] | {"signals": {"ml-scorer.p_fraud": 0.5}}
    assert "proposed_findings" not in str(decision["result"])
    verified = client.post(f"/v1/decisions/{decision['id']}/verify", headers=ADMIN)
    assert data(verified) == {"status": "reproduced", "differences": []}
    officer = client.get(f"/v1/decisions/{decision['id']}", headers=VERIFIER)
    assert officer.status_code == 200, officer.text
    assert "proposed_findings" not in officer.text
