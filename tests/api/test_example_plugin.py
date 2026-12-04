from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from app import MODEL_VERSION, PLUGIN_ID, SIGNAL, create_app
from fastapi import FastAPI
from fastapi.testclient import TestClient

from portorium.auth.keys import SERVICE_SUBJECT, PlatformKeys
from portorium.plugins.contract import PluginManifest, SignalRequest, SignalResponse
from tests.conftest import FakePluginHosts
from tests.factories import declaration, declaration_payload, line, policy_payload
from tests.support import (
    ADMIN,
    AUDITOR,
    INSPECTING_CONNECTOR,
    OTHER_ADMIN,
    PUBLIC_URL,
    data,
    make_settings,
)

MANIFEST_PATH = Path(__file__).parents[2] / "examples/plugins/value_outlier/manifest.json"
REFERENCE = 5.0


@pytest.fixture(scope="module")
def keys() -> PlatformKeys:
    return PlatformKeys.load(make_settings())


@pytest.fixture
def plugin(keys: PlatformKeys) -> TestClient:
    app = create_app(
        core_url=PUBLIC_URL, reference_value_per_kg=REFERENCE, public_key=keys.public_key
    )
    return TestClient(app)


def _service_token(keys: PlatformKeys, sub: str = SERVICE_SUBJECT, aud: str = PLUGIN_ID) -> str:
    return keys.issue_token(sub, aud, [], 60).token


def _request(value: str, weight: str) -> dict[str, Any]:
    declared = declaration(line_items=[line(customs_value=value, gross_weight_kg=weight)])
    return SignalRequest(request_id="req-1", declaration=declared).model_dump(mode="json")


def _score(plugin: TestClient, keys: PlatformKeys, value: str, weight: str) -> SignalResponse:
    response = plugin.post(
        "/v1/signals",
        json=_request(value, weight),
        headers={"Authorization": f"Bearer {_service_token(keys)}"},
    )
    assert response.status_code == 200, response.text
    return SignalResponse.model_validate(response.json())


def test_manifest_is_valid_and_matches_what_the_plugin_emits() -> None:
    manifest = PluginManifest.model_validate(json.loads(MANIFEST_PATH.read_text()))

    assert manifest.id == PLUGIN_ID
    assert manifest.signals == [SIGNAL]
    assert manifest.kind == "signal_provider"


def test_health_needs_no_token(plugin: TestClient) -> None:
    assert plugin.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("value", "weight", "expected"),
    [
        ("5000", "1000", 0.0),
        ("9000", "1000", 0.0),
        ("2500", "1000", 0.5),
        ("1000", "1000", 0.8),
        ("0", "1000", 1.0),
        ("1000", "0", 0.0),
    ],
    ids=["at-reference", "above", "half", "fifth", "free", "no-weight"],
)
def test_score_rises_as_value_per_kilogram_falls_below_the_reference(
    plugin: TestClient, keys: PlatformKeys, value: str, weight: str, expected: float
) -> None:
    answer = _score(plugin, keys, value, weight)

    (signal,) = answer.signals
    assert (signal.name, signal.score) == (SIGNAL, expected)
    assert answer.model_version == MODEL_VERSION
    assert signal.summary
    assert "toy" in signal.summary.lower() or signal.explanations


def test_answer_satisfies_the_core_contract_with_explanations(
    plugin: TestClient, keys: PlatformKeys
) -> None:
    answer = _score(plugin, keys, "1450", "1000")

    labels = {
        explanation.label: explanation.detail for explanation in answer.signals[0].explanations
    }
    assert labels == {"Declared value per kg": "1.45", "Reference value per kg": "5.00"}
    assert answer.signals[0].score == 0.71


def test_request_without_a_valid_core_token_is_refused(
    plugin: TestClient, keys: PlatformKeys
) -> None:
    other_core = PlatformKeys.load(make_settings(signing_key_pem=None))
    expired = keys.issue_token(SERVICE_SUBJECT, PLUGIN_ID, [], -30).token
    wrong_issuer = jwt.encode(
        {
            "iss": "http://elsewhere",
            "sub": SERVICE_SUBJECT,
            "aud": PLUGIN_ID,
            "exp": time.time() + 60,
        },
        keys.private_key,
        algorithm="RS256",
    )
    tokens = {
        "missing": None,
        "garbage": "not-a-token",
        "another-plugin": _service_token(keys, aud="ml-scorer"),
        "another-core": _service_token(other_core),
        "expired": expired,
        "wrong-issuer": wrong_issuer,
    }

    statuses = {
        name: plugin.post(
            "/v1/signals",
            json=_request("1000", "1000"),
            headers={"Authorization": f"Bearer {token}"} if token else {},
        ).status_code
        for name, token in tokens.items()
    }

    assert statuses == dict.fromkeys(tokens, 401)


def test_token_delegated_by_a_user_cannot_ask_for_signals(
    plugin: TestClient, keys: PlatformKeys
) -> None:
    delegated = keys.issue_token("alice", PLUGIN_ID, ["verifier"], 60).token

    response = plugin.post(
        "/v1/signals",
        json=_request("1000", "1000"),
        headers={"Authorization": f"Bearer {delegated}"},
    )

    assert response.status_code == 403


def test_public_key_is_fetched_from_the_core_jwks_by_default(
    keys: PlatformKeys, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetched: list[str] = []

    def fetch(client: jwt.PyJWKClient) -> Any:
        fetched.append(client.uri)
        return keys.jwks()

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch)
    monkeypatch.setenv("PORTORIUM_CORE_URL", PUBLIC_URL + "/")
    monkeypatch.setenv("VALUE_OUTLIER_REFERENCE_PER_KG", "10")
    plugin = TestClient(create_app())

    answer = _score(plugin, keys, "5000", "1000")

    assert fetched == [f"{PUBLIC_URL}/.well-known/jwks.json"]
    assert answer.signals[0].score == 0.5


def test_reference_must_be_positive() -> None:
    with pytest.raises(ValueError, match="reference"):
        create_app(core_url=PUBLIC_URL, reference_value_per_kg=0)


# --- end to end: the core calls the plugin ------------------------------------------


def _bridge(plugin_app: FastAPI) -> Any:
    """Deliver the core's outgoing HTTP request to the plugin application."""
    plugin = TestClient(plugin_app)

    def handler(request: httpx.Request) -> httpx.Response:
        answer = plugin.request(
            request.method,
            request.url.path,
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(answer.status_code, content=answer.content, headers=answer.headers)

    return handler


def test_core_decides_with_the_example_plugin_and_reproduces_the_decision(
    client: TestClient, app: FastAPI, plugin_hosts: FakePluginHosts
) -> None:
    plugin_app = create_app(
        core_url=PUBLIC_URL,
        reference_value_per_kg=REFERENCE,
        public_key=app.state.context.keys.public_key,
    )
    plugin_hosts.handlers["value-outlier"] = _bridge(plugin_app)
    manifest = json.loads(MANIFEST_PATH.read_text())
    threshold = {
        "signal": f"{PLUGIN_ID}.{SIGNAL}",
        "at_least": 0.6,
        "channel": "red",
        "control_type": "physical",
    }
    policy = client.post(
        "/v1/policies", json=policy_payload(signal_thresholds=[threshold]), headers=ADMIN
    )
    client.post(f"/v1/policies/{data(policy)['version']}/approve", headers=OTHER_ADMIN)
    assert client.post("/v1/plugins", json=manifest, headers=ADMIN).status_code == 201
    client.post(f"/v1/plugins/{PLUGIN_ID}/enable", json={"reason": "evaluated"}, headers=ADMIN)
    health = client.get(f"/v1/plugins/{PLUGIN_ID}/health", headers=AUDITOR)
    cheap = declaration_payload(
        declaration_id="D-CHEAP", line_items=[line(customs_value="500", gross_weight_kg="500")]
    )
    fair = declaration_payload(
        declaration_id="D-FAIR", line_items=[line(customs_value="10000", gross_weight_kg="500")]
    )

    flagged = data(client.post("/v1/decisions", json=cheap, headers=INSPECTING_CONNECTOR))
    cleared = data(client.post("/v1/decisions", json=fair, headers=INSPECTING_CONNECTOR))
    verification = client.post(f"/v1/decisions/{flagged['id']}/verify", headers=AUDITOR)
    chain = client.get("/v1/audit/verify", headers=AUDITOR)

    assert data(health) == {"status": "up", "detail": "HTTP 200"}
    assert (flagged["channel"], flagged["control_type"]) == ("red", "physical")
    assert flagged["result"]["signals"] == {"value-outlier.low_value_per_kg": 0.8}
    assert flagged["result"]["basis"]["layer"] == "signals"
    (call,) = flagged["plugin_calls"]
    assert (call["plugin_id"], call["status"], call["model_version"]) == (
        PLUGIN_ID,
        "ok",
        MODEL_VERSION,
    )
    assert (cleared["channel"], cleared["control_type"]) == ("green", "none")
    assert cleared["result"]["signals"] == {"value-outlier.low_value_per_kg": 0.0}
    assert data(verification) == {"status": "reproduced", "differences": []}
    assert data(chain)["valid"] is True
