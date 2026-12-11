from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.main import create_app
from portorium.rules import service as rules_service
from portorium.rules.orm import RuleVersion
from tests.conftest import FakePluginHosts, build_app
from tests.factories import declaration_payload
from tests.support import (
    AUTHOR,
    INTEGRATOR,
    active_policy,
    data,
    enabled_plugin,
    error,
    make_settings,
    rule_payload,
)

PUBLIC_PATHS = {
    "/health",
    "/ready",
    "/.well-known/jwks.json",
    "/.well-known/report-keys.json",
    "/v1/console/config",
}
DOCUMENTATION_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


# --- unauthenticated system routes ---------------------------------------------------


def test_health_and_ready_answer_without_a_token(client: TestClient) -> None:
    health = client.get("/health")
    ready = client.get("/ready")

    assert health.status_code == 200
    assert health.json() == {"data": {"status": "ok"}, "error": None, "meta": None}
    assert ready.status_code == 200
    assert ready.json() == {"data": {"status": "ready"}, "error": None, "meta": None}


def test_ready_reports_an_unreachable_database(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("portorium.system_api.ping", lambda engine: False)

    response = client.get("/ready")

    assert response.status_code == 503
    assert error(response)["code"] == "unavailable"


def test_jwks_publishes_only_the_public_key(client: TestClient) -> None:
    response = client.get("/.well-known/jwks.json")

    assert response.status_code == 200
    (key,) = response.json()["keys"]
    assert set(key) == {"kty", "n", "e", "alg", "use", "kid"}
    assert key["kty"] == "RSA"


# --- authorisation on every route ----------------------------------------------------


def _documented_operations(app: FastAPI) -> list[tuple[str, str]]:
    return [
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    ]


def test_every_other_route_refuses_a_request_without_a_token(app: FastAPI) -> None:
    client = TestClient(app)
    protected = [
        (method, path) for method, path in _documented_operations(app) if path not in PUBLIC_PATHS
    ]

    for method, path in protected:
        concrete = path.format(
            rule_id="R-1",
            version=1,
            plugin_id="p-1",
            decision_id="d-1",
            declaration_id="D-1",
            inspection_id="i-1",
            report_id="r-1",
        )
        response = client.request(method, concrete)
        assert response.status_code == 401, (method, path)
        assert error(response)["code"] == "unauthenticated"
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert len(protected) == 72
    assert {path for _, path in protected if not path.startswith("/v1/")} == set()


def test_interactive_documentation_is_served_in_development_only(client: TestClient) -> None:
    production = make_settings(
        env="production",
        database_url="postgresql://portorium@db.invalid/portorium",
        auth_mode="oidc",
        oidc_issuer="https://idp.test",
        oidc_audience="portorium",
        oidc_jwks_url="https://idp.test/certs",
        dev_auth_secret=None,
    )
    hardened = TestClient(create_app(production))

    served = [client.get(path).status_code for path in sorted(DOCUMENTATION_PATHS)]
    hidden = [hardened.get(path).status_code for path in sorted(DOCUMENTATION_PATHS)]

    assert served == [200, 200, 200, 200]
    assert hidden == [404, 404, 404, 404]
    assert hardened.get("/health").status_code == 200
    assert hardened.get("/.well-known/jwks.json").status_code == 200
    assert hardened.get("/v1/rules").status_code == 401


@pytest.mark.parametrize(
    "authorization",
    ["", "Basic dXNlcjpwYXNz", "Bearer", "Bearer   ", "Token abc", "Bearer not.a.jwt"],
)
def test_malformed_authorization_header_is_unauthenticated(
    client: TestClient, authorization: str
) -> None:
    response = client.get("/v1/rules", headers={"Authorization": authorization})

    assert response.status_code == 401
    assert error(response) == {
        "code": "unauthenticated",
        "message": "A valid bearer token is required.",
        "details": None,
    }


# --- request id ----------------------------------------------------------------------


def test_each_response_carries_its_own_request_id(client: TestClient) -> None:
    first = client.get("/health", headers={"X-Request-ID": "chosen-by-the-client"})
    second = client.get("/v1/rules")
    third = client.get("/nowhere")

    ids = [response.headers["X-Request-ID"] for response in (first, second, third)]
    assert len(set(ids)) == 3
    assert all(str(uuid.UUID(value)) == value for value in ids)


def test_plugins_receive_the_request_id_of_the_decision(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    answer = {"model_version": "m", "signals": [{"name": "p_fraud", "score": 0.1}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)

    response = client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR)

    (request,) = plugin_hosts.requests
    assert json.loads(request.content)["request_id"] == response.headers["X-Request-ID"]


def test_request_is_logged_with_its_id_and_without_query_or_credentials(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="portorium.middleware"):
        response = client.get("/v1/rules", params={"status": "active"}, headers=AUTHOR)

    (record,) = [r for r in caplog.records if r.getMessage() == "request"]
    logged: dict[str, Any] = record.__dict__
    assert (logged["method"], logged["path"], logged["status"]) == ("GET", "/v1/rules", 200)
    assert logged["request_id"] == response.headers["X-Request-ID"]
    assert logged["duration_ms"] >= 0
    assert "Bearer" not in caplog.text
    assert "status=active" not in caplog.text


# --- errors --------------------------------------------------------------------------


def test_unknown_route_and_wrong_method_use_the_error_envelope(client: TestClient) -> None:
    missing = client.get("/v1/nowhere")
    wrong_method = client.delete("/health")

    assert (missing.status_code, error(missing)["code"]) == (404, "not_found")
    assert (wrong_method.status_code, error(wrong_method)["code"]) == (405, "method_not_allowed")


def test_body_that_is_not_json_is_an_invalid_request(client: TestClient) -> None:
    response = client.post(
        "/v1/rules",
        content=b'{"title": ',
        headers={**AUTHOR, "Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert error(response)["code"] == "invalid_request"


def test_absurdly_nested_expression_is_refused_cleanly(client: TestClient) -> None:
    expression: dict[str, Any] = {"type": "comparison", "field": "hs.chapter", "op": "equals"}
    for _ in range(600):
        expression = {"type": "not", "child": expression}

    response = client.post("/v1/rules", json=rule_payload(expression=expression), headers=AUTHOR)

    assert response.status_code in {400, 422}
    assert error(response)["code"] == "invalid_request"


def test_unexpected_failure_is_a_500_that_reveals_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def explode(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("connection string postgresql://user:hunter2@db")

    monkeypatch.setattr(rules_service, "list_versions", explode)

    with caplog.at_level(logging.ERROR, logger="portorium.middleware"):
        response = client.get("/v1/rules", headers=AUTHOR)

    assert response.status_code == 500
    assert error(response) == {
        "code": "internal_error",
        "message": "An unexpected error occurred.",
        "details": None,
    }
    assert "hunter2" not in response.text
    assert "Traceback" not in response.text
    (record,) = [r for r in caplog.records if r.getMessage() == "unhandled_error"]
    assert record.__dict__["error_type"] == "RuntimeError"
    assert record.__dict__["request_id"] == response.headers["X-Request-ID"]
    assert "hunter2" not in caplog.text


# --- one transaction per request -----------------------------------------------------


def _counts(db: Session) -> tuple[int, int]:
    rules = len(db.execute(select(RuleVersion)).all())
    entries = len(db.execute(select(AuditEntry)).all())
    return rules, entries


def test_change_is_not_stored_when_its_audit_entry_cannot_be_written(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("audit storage failed")

    monkeypatch.setattr("portorium.audit.service.append", refuse)

    response = client.post("/v1/rules", json=rule_payload(), headers=AUTHOR)

    assert response.status_code == 500
    assert _counts(db) == (0, 0)


def test_audit_entry_is_not_stored_when_the_change_fails_afterwards(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    from portorium.rules import api as rules_api

    def fail_after_writing(rule: object) -> None:
        raise RuntimeError("failed after the service wrote the rule and its audit entry")

    monkeypatch.setattr(rules_api, "_out", fail_after_writing)

    response = client.post("/v1/rules", json=rule_payload(), headers=AUTHOR)

    assert response.status_code == 500
    assert _counts(db) == (0, 0)


def test_client_is_not_told_of_success_when_the_commit_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    def fail(self: Session) -> None:
        raise RuntimeError("commit failed")

    with monkeypatch.context() as patched:
        patched.setattr(Session, "commit", fail)
        response = client.post("/v1/rules", json=rule_payload(), headers=AUTHOR)

    assert response.status_code == 500
    assert error(response)["code"] == "internal_error"
    assert _counts(db) == (0, 0)


def test_successful_change_and_its_audit_entry_are_both_stored(
    client: TestClient, db: Session
) -> None:
    rule = data(client.post("/v1/rules", json=rule_payload(), headers=AUTHOR))

    entry = db.execute(select(AuditEntry)).scalar_one()
    assert _counts(db) == (1, 1)
    assert (entry.action, entry.entity_id, entry.actor) == (
        "rule.created",
        rule["rule_id"],
        "author-ann",
    )
    assert len(entry.details["content_sha256"]) == 64


# --- request size limit --------------------------------------------------------------


@pytest.fixture
def small_client(plugin_hosts: FakePluginHosts) -> Iterator[TestClient]:
    with TestClient(build_app(make_settings(max_request_bytes=2000))) as client:
        yield client


def _padded_rule(size: int) -> bytes:
    """A valid rule body of exactly ``size`` bytes."""
    base = json.dumps(rule_payload(hypothesis="")).encode()
    padding = size - len(base)
    assert padding > 0
    return json.dumps(rule_payload(hypothesis="h" * padding)).encode()


def test_body_at_the_limit_is_accepted_and_one_byte_more_is_refused(
    small_client: TestClient,
) -> None:
    headers = {**AUTHOR, "Content-Type": "application/json"}

    at_limit = small_client.post("/v1/rules", content=_padded_rule(2000), headers=headers)
    over = small_client.post("/v1/rules", content=_padded_rule(2001), headers=headers)

    assert at_limit.status_code == 201
    assert over.status_code == 413
    assert error(over)["code"] == "payload_too_large"
    assert "X-Request-ID" in over.headers


def test_limit_also_applies_when_no_content_length_is_announced(
    small_client: TestClient,
) -> None:
    def chunks() -> Iterator[bytes]:
        body = _padded_rule(4000)
        for start in range(0, len(body), 500):
            yield body[start : start + 500]

    response = small_client.post(
        "/v1/rules", content=chunks(), headers={**AUTHOR, "Content-Type": "application/json"}
    )

    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert error(response)["code"] == "payload_too_large"


def test_oversized_request_is_refused_before_authentication(small_client: TestClient) -> None:
    response = small_client.post("/v1/rules", content=b"x" * 5000)

    assert response.status_code == 413


def test_report_keys_are_published_apart_from_the_token_key_set() -> None:
    """Retired keys check old reports. They are never added to the token JWKS, whose readers
    ignore a retirement mark and would keep accepting tokens signed with them."""
    from portorium.auth.keys import PlatformKeys

    old = PlatformKeys.load(make_settings(signing_key_pem=None))
    retired = {"keys": [old.jwks()["keys"][0] | {"retired_at": "2026-12-01T00:00:00+00:00"}]}
    app = build_app(make_settings(report_retired_keys=json.dumps(retired)))

    with TestClient(app) as client:
        published = client.get("/.well-known/report-keys.json")
        tokens = client.get("/.well-known/jwks.json").json()

    assert published.status_code == 200
    assert [(key["kid"], key["retired_at"]) for key in published.json()["keys"]] == [
        (tokens["keys"][0]["kid"], None),
        (old.kid, "2026-12-01T00:00:00+00:00"),
    ]
    assert [key["kid"] for key in tokens["keys"]] == [tokens["keys"][0]["kid"]]
