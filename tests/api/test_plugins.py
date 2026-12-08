from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from portorium.auth.principal import Principal
from portorium.errors import Forbidden, InvalidRequest
from portorium.plugins import service
from portorium.plugins.contract import PluginManifest
from tests.conftest import FakePluginHosts, build_app
from tests.support import (
    ADMIN,
    AUDITOR,
    AUTHOR,
    PUBLIC_URL,
    VERIFIER,
    bearer_at,
    data,
    enabled_plugin,
    error,
    make_settings,
    manifest_payload,
)

ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


def _register(client: TestClient, **overrides: Any) -> Any:
    return client.post("/v1/plugins", json=manifest_payload(**overrides), headers=ADMIN)


def _manifest(**overrides: Any) -> PluginManifest:
    return PluginManifest.model_validate(manifest_payload(**overrides))


# --- registry ------------------------------------------------------------------------


def test_registered_plugin_starts_disabled(client: TestClient) -> None:
    response = _register(client)

    assert response.status_code == 201
    plugin = data(response)
    assert (plugin["id"], plugin["enabled"], plugin["registered_by"]) == (
        "ml-scorer",
        False,
        "admin-cy",
    )
    assert plugin["manifest"]["signals"] == ["p_fraud"]
    assert plugin["manifest"]["base_url"].startswith("http://ml-scorer.test")
    assert plugin["manifest"]["health_path"] == "/health"


def test_registering_the_same_id_twice_is_a_conflict(client: TestClient) -> None:
    _register(client)

    response = _register(client, name="Another")

    assert response.status_code == 409
    assert error(response)["code"] == "conflict"


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "Bad Id"},
        {"signals": []},
        {"version": "one"},
        {"base_url": "ftp://ml-scorer.test"},
        {"timeout_ms": 50},
        {"unexpected": 1},
        {"base_url": "http://user:secret@ml-scorer.test"},
        {"base_url": "http://ml-scorer.test/?target=x"},
    ],
    ids=[
        "bad-id",
        "no-signals",
        "bad-version",
        "not-http",
        "tiny-timeout",
        "unknown-field",
        "credentials-in-url",
        "query-in-url",
    ],
)
def test_invalid_manifest_is_refused(client: TestClient, overrides: dict[str, Any]) -> None:
    response = _register(client, **overrides)

    assert response.status_code == 422
    assert error(response)["code"] == "invalid_request"
    assert "secret" not in response.text


def test_plugins_are_listed_and_read(client: TestClient) -> None:
    _register(client)
    _register(client, **ASSISTANT)

    listing = client.get("/v1/plugins", headers=VERIFIER)
    one = client.get("/v1/plugins/legal-assistant", headers=AUDITOR)
    missing = client.get("/v1/plugins/nobody", headers=AUDITOR)

    assert [plugin["id"] for plugin in data(listing)] == ["legal-assistant", "ml-scorer"]
    assert data(one)["manifest"]["kind"] == "assistant"
    assert (missing.status_code, error(missing)["code"]) == (404, "not_found")


def test_manifest_can_be_replaced_under_the_same_id(client: TestClient) -> None:
    enabled_plugin(client)
    newer = manifest_payload(version="2.0.0", signals=["p_fraud", "p_undervaluation"])

    response = client.put("/v1/plugins/ml-scorer", json=newer, headers=ADMIN)
    other_id = client.put("/v1/plugins/ml-scorer", json=manifest_payload(id="other"), headers=ADMIN)
    unknown = client.put("/v1/plugins/nobody", json=manifest_payload(id="nobody"), headers=ADMIN)

    assert response.status_code == 200
    replaced = data(response)
    assert replaced["manifest"]["version"] == "2.0.0"
    assert replaced["manifest"]["signals"] == ["p_fraud", "p_undervaluation"]
    assert (other_id.status_code, unknown.status_code) == (422, 404)


def test_enabling_and_disabling_need_a_reason(client: TestClient) -> None:
    _register(client)

    without = client.post("/v1/plugins/ml-scorer/enable", json={}, headers=ADMIN)
    enabled = client.post("/v1/plugins/ml-scorer/enable", json={"reason": "ok"}, headers=ADMIN)
    again = client.post("/v1/plugins/ml-scorer/enable", json={"reason": "ok"}, headers=ADMIN)
    no_reason = client.post("/v1/plugins/ml-scorer/disable", headers=ADMIN)
    disabled = client.post("/v1/plugins/ml-scorer/disable", json={"reason": "drift"}, headers=ADMIN)
    unknown = client.post("/v1/plugins/nobody/enable", json={"reason": "ok"}, headers=ADMIN)

    assert (without.status_code, no_reason.status_code) == (422, 422)
    assert (enabled.status_code, data(enabled)["enabled"]) == (200, True)
    assert again.status_code == 409
    assert (disabled.status_code, data(disabled)["enabled"]) == (200, False)
    assert unknown.status_code == 404


# --- host allowlist ------------------------------------------------------------------


def test_host_must_be_in_the_allowlist_when_one_is_set() -> None:
    settings = make_settings(plugin_allowed_hosts=["ml-scorer.test"])

    service.ensure_address_allowed(_manifest(base_url="http://ML-Scorer.test:8080"), settings)
    with pytest.raises(InvalidRequest):
        service.ensure_address_allowed(_manifest(base_url="http://evil.test"), settings)
    with pytest.raises(InvalidRequest):
        service.ensure_address_allowed(_manifest(base_url="http://ml-scorer.test.evil"), settings)


def test_empty_allowlist_allows_any_host_in_development_and_none_in_production() -> None:
    production = make_settings(
        env="production",
        database_url="postgresql://portorium@db/portorium",
        auth_mode="oidc",
        oidc_issuer="https://idp.test",
        oidc_audience="portorium",
        oidc_jwks_url="https://idp.test/certs",
    )

    service.ensure_address_allowed(_manifest(), make_settings())
    with pytest.raises(InvalidRequest):
        service.ensure_address_allowed(_manifest(), production)


@pytest.fixture
def allowlisted_client(plugin_hosts: FakePluginHosts) -> TestClient:
    return TestClient(build_app(make_settings(plugin_allowed_hosts=["ml-scorer.test"])))


def test_allowlist_is_enforced_on_registration_and_replacement(
    allowlisted_client: TestClient,
) -> None:
    client = allowlisted_client

    refused = _register(client, base_url="http://elsewhere.test")
    accepted = _register(client)
    moved = client.put(
        "/v1/plugins/ml-scorer",
        json=manifest_payload(base_url="http://elsewhere.test"),
        headers=ADMIN,
    )

    assert (refused.status_code, accepted.status_code, moved.status_code) == (422, 201, 422)
    assert error(refused)["code"] == "invalid_request"


# --- health --------------------------------------------------------------------------


def test_health_reports_up_when_the_plugin_answers(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    _register(client, health_path="/healthz")
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, text="fine")

    response = client.get("/v1/plugins/ml-scorer/health", headers=VERIFIER)

    assert data(response) == {"status": "up", "detail": "HTTP 200"}
    (request,) = plugin_hosts.requests
    assert (request.method, request.url.path) == ("GET", "/healthz")
    assert "Authorization" not in request.headers


def test_health_reports_down_without_relaying_what_the_plugin_said(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    _register(client)
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(
        503, text="db password is hunter2"
    )
    failing = client.get("/v1/plugins/ml-scorer/health", headers=VERIFIER)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to 10.0.0.7", request=request)

    plugin_hosts.handlers["ml-scorer.test"] = unreachable
    refused = client.get("/v1/plugins/ml-scorer/health", headers=VERIFIER)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    plugin_hosts.handlers["ml-scorer.test"] = slow
    timed_out = client.get("/v1/plugins/ml-scorer/health", headers=VERIFIER)

    assert data(failing) == {"status": "down", "detail": "HTTP 503"}
    assert data(refused) == {"status": "down", "detail": "unreachable"}
    assert data(timed_out) == {"status": "down", "detail": "timeout"}
    assert "hunter2" not in failing.text
    assert "10.0.0.7" not in refused.text


# --- delegated tokens ----------------------------------------------------------------


def test_user_gets_a_token_bound_to_the_plugin_and_to_themselves(
    client: TestClient, app: FastAPI
) -> None:
    enabled_plugin(client, **ASSISTANT)

    response = client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    issued = data(response)
    assert set(issued) == {"token", "expires_at"}
    jwk = client.get("/.well-known/jwks.json").json()["keys"][0]
    claims = jwt.decode(
        issued["token"],
        jwt.PyJWK.from_dict(jwk).key,
        algorithms=["RS256"],
        audience="legal-assistant",
        issuer=PUBLIC_URL,
    )
    assert (claims["sub"], claims["roles"]) == ("author-ann", ["rule_author"])
    expires_at = datetime.fromisoformat(issued["expires_at"])
    remaining = expires_at - datetime.now(UTC)
    assert timedelta(seconds=880) < remaining <= timedelta(seconds=900)


def test_no_token_is_issued_for_a_disabled_or_unknown_plugin(client: TestClient) -> None:
    _register(client, **ASSISTANT)

    disabled = client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR)
    unknown = client.post("/v1/plugins/nobody/token", headers=AUTHOR)

    assert (disabled.status_code, error(disabled)["code"]) == (409, "conflict")
    assert unknown.status_code == 404


def test_delegated_token_cannot_be_used_to_obtain_another_token(client: TestClient) -> None:
    enabled_plugin(client, **ASSISTANT)
    token = data(client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR))["token"]

    response = client.post(
        "/v1/plugins/legal-assistant/token", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 403
    assert error(response)["code"] == "forbidden"


def test_token_service_refuses_a_delegated_caller_whatever_its_permissions(
    client: TestClient, app: FastAPI
) -> None:
    enabled_plugin(client, **ASSISTANT)
    delegated = Principal("author-ann", frozenset({"rule_author"}), "legal-assistant")

    context = app.state.context

    with app.state.session_factory() as session, pytest.raises(Forbidden):
        service.issue_delegated_token(
            session, "legal-assistant", delegated, context.keys, context.settings
        )


def test_a_delegated_token_carries_the_office_of_its_user(client: TestClient) -> None:
    enabled_plugin(client, **ASSISTANT)

    scoped = client.post(
        "/v1/plugins/legal-assistant/token", headers=bearer_at("NBO", "flo", "verifier")
    )
    unscoped = client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR)

    claims = [
        jwt.decode(data(response)["token"], options={"verify_signature": False})
        for response in (scoped, unscoped)
    ]
    assert claims[0]["office"] == "NBO"
    assert "office" not in claims[1]
