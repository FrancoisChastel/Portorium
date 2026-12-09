"""A plugin is someone else's service: what the core does when its record or its
address can no longer be trusted."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.errors import InvalidRequest
from portorium.plugins import service
from portorium.plugins.contract import PluginManifest
from portorium.plugins.orm import Plugin
from tests.conftest import FakePluginHosts
from tests.factories import declaration_payload
from tests.support import (
    ADMIN,
    AUTHOR,
    INSPECTING_CONNECTOR,
    VERIFIER,
    active_policy,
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
PRODUCTION = {
    "env": "production",
    "database_url": "postgresql://portorium@db/portorium",
    "auth_mode": "oidc",
    "oidc_issuer": "https://idp.test",
    "oidc_audience": "portorium",
    "oidc_jwks_url": "https://idp.test/certs",
    "dev_auth_secret": None,
}


def _answer(request: httpx.Request) -> httpx.Response:
    body = {"model_version": "m", "signals": [{"name": "p_fraud", "score": 0.9}]}
    return httpx.Response(200, json=body)


def _decide(client: TestClient) -> dict[str, Any]:
    response = client.post(
        "/v1/decisions", json=declaration_payload(), headers=INSPECTING_CONNECTOR
    )
    assert response.status_code == 201, response.text
    decision: dict[str, Any] = data(response)
    return decision


def _corrupt(db: Session, plugin_id: str, **changes: Any) -> None:
    """Edit a stored manifest behind the API's back, as a faulty migration or an intruder could."""
    plugin = db.get(Plugin, plugin_id)
    assert plugin is not None
    manifest = copy.deepcopy(plugin.manifest)
    manifest.update(changes)
    plugin.manifest = manifest
    db.commit()


def _restrict_hosts(app: FastAPI, *hosts: str) -> None:
    """Stand in for a restart with a tighter PORTORIUM_PLUGIN_ALLOWED_HOSTS."""
    settings = make_settings(plugin_allowed_hosts=list(hosts))
    app.state.context = dataclasses.replace(app.state.context, settings=settings)


# --- manifests -----------------------------------------------------------------------


def test_replacing_the_manifest_of_an_enabled_plugin_disables_it(client: TestClient) -> None:
    enabled_plugin(client)

    replaced = client.put(
        "/v1/plugins/ml-scorer", json=manifest_payload(version="2.0.0"), headers=ADMIN
    )
    enabled_again = client.post(
        "/v1/plugins/ml-scorer/enable", json={"reason": "reviewed 2.0.0"}, headers=ADMIN
    )

    assert (replaced.status_code, data(replaced)["enabled"]) == (200, False)
    assert data(replaced)["manifest"]["version"] == "2.0.0"
    assert (enabled_again.status_code, data(enabled_again)["enabled"]) == (200, True)


def test_plugin_audit_entries_identify_the_exact_manifest(client: TestClient, db: Session) -> None:
    enabled_plugin(client, timeout_ms=700)
    newer = manifest_payload(version="2.0.0", timeout_ms=900)
    client.put("/v1/plugins/ml-scorer", json=newer, headers=ADMIN)

    entries = {
        entry.action: entry.details
        for entry in db.execute(select(AuditEntry).order_by(AuditEntry.seq)).scalars()
    }
    stored = db.get(Plugin, "ml-scorer")
    assert stored is not None
    canonical = json.dumps(stored.manifest, sort_keys=True, separators=(",", ":"))
    assert entries["plugin.registered"]["timeout_ms"] == 700
    assert entries["plugin.updated"]["timeout_ms"] == 900
    assert entries["plugin.updated"]["was_enabled"] is True
    assert (
        entries["plugin.updated"]["manifest_sha256"]
        == hashlib.sha256(canonical.encode()).hexdigest()
    )
    assert (
        entries["plugin.registered"]["manifest_sha256"]
        != entries["plugin.updated"]["manifest_sha256"]
    )
    assert len(entries["plugin.registered"]["manifest_sha256"]) == 64


def test_plugin_audit_entries_name_the_capabilities_the_core_will_call(
    client: TestClient, db: Session
) -> None:
    suggester = {
        "id": "text-to-finding",
        "kind": "assistant",
        "signals": [],
        "base_url": "http://text-to-finding.test",
        "capabilities": ["text_to_findings"],
    }
    enabled_plugin(client)
    enabled_plugin(client, **suggester)
    client.put(
        "/v1/plugins/text-to-finding",
        json=manifest_payload(**suggester, version="2.0.0"),
        headers=ADMIN,
    )

    audited = [
        (entry.action, entry.entity_id, entry.details["capabilities"])
        for entry in db.execute(select(AuditEntry).order_by(AuditEntry.seq)).scalars()
        if entry.action in ("plugin.registered", "plugin.updated")
    ]

    assert audited == [
        ("plugin.registered", "ml-scorer", []),
        ("plugin.registered", "text-to-finding", ["text_to_findings"]),
        ("plugin.updated", "text-to-finding", ["text_to_findings"]),
    ]


# --- addresses -----------------------------------------------------------------------


def test_production_requires_https_and_an_allowlisted_host() -> None:
    settings = make_settings(**PRODUCTION, plugin_allowed_hosts=["ml-scorer.test"])

    def manifest(base_url: str) -> PluginManifest:
        return PluginManifest.model_validate(manifest_payload(base_url=base_url))

    service.ensure_address_allowed(manifest("https://ml-scorer.test"), settings)
    with pytest.raises(InvalidRequest, match="https"):
        service.ensure_address_allowed(manifest("http://ml-scorer.test"), settings)
    with pytest.raises(InvalidRequest):
        service.ensure_address_allowed(manifest("https://elsewhere.test"), settings)
    with pytest.raises(InvalidRequest, match="PORTORIUM_PLUGIN_ALLOWED_HOSTS"):
        service.ensure_address_allowed(
            manifest("https://ml-scorer.test"), make_settings(**PRODUCTION)
        )


def test_development_accepts_plain_http() -> None:
    manifest = PluginManifest.model_validate(manifest_payload())

    service.ensure_address_allowed(manifest, make_settings())


# --- decisions survive an unusable plugin --------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [{"timeout_ms": 5}, {"base_url": "not a url"}, {"signals": []}, {"contract_version": "9"}],
    ids=["timeout-out-of-range", "bad-url", "no-signals", "unknown-contract"],
)
def test_plugin_whose_stored_manifest_no_longer_validates_is_skipped_and_recorded(
    client: TestClient, db: Session, plugin_hosts: FakePluginHosts, changes: dict[str, Any]
) -> None:
    active_policy(client)
    enabled_plugin(client)
    enabled_plugin(client, id="steady", base_url="http://steady.test")
    plugin_hosts.handlers["steady.test"] = _answer
    _corrupt(db, "ml-scorer", **changes)

    decision = _decide(client)

    calls = {call["plugin_id"]: call for call in decision["plugin_calls"]}
    assert (calls["ml-scorer"]["status"], calls["ml-scorer"]["error"]) == (
        "error",
        "invalid_manifest",
    )
    assert calls["steady"]["status"] == "ok"
    assert decision["result"]["signals"] == {"steady.p_fraud": 0.9}
    assert [request.url.host for request in plugin_hosts.requests] == ["steady.test"]


def test_plugin_whose_host_left_the_allowlist_is_not_called(
    client: TestClient, app: FastAPI, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    plugin_hosts.handlers["ml-scorer.test"] = _answer
    _restrict_hosts(app, "another.test")

    decision = _decide(client)

    (call,) = decision["plugin_calls"]
    assert (call["plugin_id"], call["status"], call["error"]) == (
        "ml-scorer",
        "error",
        "address_not_allowed",
    )
    assert plugin_hosts.requests == []
    assert decision["result"]["unavailable_signals"] == ["ml-scorer.p_fraud"]


def test_unusable_assistant_is_not_recorded_on_decisions(client: TestClient, db: Session) -> None:
    active_policy(client)
    enabled_plugin(client, **ASSISTANT)
    _corrupt(db, "legal-assistant", timeout_ms=5)

    assert _decide(client)["plugin_calls"] == []


# --- health and tokens ---------------------------------------------------------------


def test_health_reports_an_unusable_plugin_as_down_without_calling_it(
    client: TestClient, app: FastAPI, db: Session, plugin_hosts: FakePluginHosts
) -> None:
    enabled_plugin(client)
    enabled_plugin(client, id="other", base_url="http://other.test")
    _corrupt(db, "other", timeout_ms=5)
    _restrict_hosts(app, "other.test")

    not_allowed = client.get("/v1/plugins/ml-scorer/health", headers=VERIFIER)
    invalid = client.get("/v1/plugins/other/health", headers=VERIFIER)

    assert data(not_allowed) == {"status": "down", "detail": "address not allowed"}
    assert data(invalid) == {"status": "down", "detail": "invalid manifest"}
    assert plugin_hosts.requests == []


def test_tokens_are_delegated_to_assistants_only(client: TestClient, db: Session) -> None:
    enabled_plugin(client)
    enabled_plugin(client, **ASSISTANT)

    for_scorer = client.post("/v1/plugins/ml-scorer/token", headers=AUTHOR)
    for_assistant = client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR)
    _corrupt(db, "legal-assistant", timeout_ms=5)
    for_corrupted = client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR)

    assert (for_scorer.status_code, error(for_scorer)["code"]) == (409, "conflict")
    assert for_assistant.status_code == 200
    assert for_corrupted.status_code == 409


def test_delegated_token_is_refused_once_its_plugin_is_no_longer_an_assistant(
    client: TestClient, db: Session
) -> None:
    enabled_plugin(client, **ASSISTANT)
    token = data(client.post("/v1/plugins/legal-assistant/token", headers=AUTHOR))["token"]
    delegated = {"Authorization": f"Bearer {token}"}
    assert client.get("/v1/rules", headers=delegated).status_code == 200

    _corrupt(db, "legal-assistant", kind="signal_provider", signals=["x"])

    assert client.get("/v1/rules", headers=delegated).status_code == 401
