from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from itertools import combinations
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.auth.dev_sign_in import RoleName
from portorium.auth.permissions import ROLE_PERMISSIONS, conflicting_roles
from portorium.main import create_app
from portorium.settings import Settings
from tests.support import bearer, data, error, make_settings

SIGN_IN = "/v1/dev/sign-in"
OIDC = {
    "auth_mode": "oidc",
    "oidc_issuer": "https://idp.test",
    "oidc_audience": "portorium",
    "oidc_jwks_url": "https://idp.test/certs",
    "dev_auth_secret": None,
}


@pytest.fixture
def settings() -> Settings:
    """These tests need the route, which takes an explicit opt-in."""
    return make_settings(dev_sign_in=True)


def _sign_in(client: TestClient, **body: Any) -> Any:
    return client.post(SIGN_IN, json={"subject": "admin-a", "roles": ["risk_admin"]} | body)


def test_development_sign_in_returns_a_token_the_api_accepts(client: TestClient) -> None:
    before = datetime.now(UTC)

    response = _sign_in(client)

    assert response.status_code == 200
    signed_in = data(response)
    assert set(signed_in) == {"token", "expires_at"}
    expires_at = datetime.fromisoformat(signed_in["expires_at"])
    assert before + timedelta(hours=1) < expires_at <= datetime.now(UTC) + timedelta(hours=8)
    headers = {"Authorization": f"Bearer {signed_in['token']}"}
    assert client.get("/v1/taxonomies", headers=headers).status_code == 200


def test_the_token_carries_exactly_the_roles_asked_for(client: TestClient) -> None:
    token = data(_sign_in(client, subject="officer-m", roles=["verifier"]))["token"]
    headers = {"Authorization": f"Bearer {token}"}

    reading = client.get("/v1/taxonomies", headers=headers)
    writing = client.post("/v1/taxonomies", json={}, headers=headers)

    assert reading.status_code == 200
    assert (writing.status_code, error(writing)["code"]) == (403, "forbidden")


@pytest.mark.parametrize(
    "body",
    [
        {"roles": ["superuser"]},
        {"roles": ["risk_admin", "root"]},
        {"roles": []},
        {"roles": ["risk_admin", "risk_admin"]},
        {"roles": "risk_admin"},
        {"subject": ""},
        {"subject": " admin-a"},
        {"subject": "admin a"},
        {"subject": "admin\na"},
        {"subject": "a" * 129},
        {"subject": "admin-a", "extra": True},
    ],
)
def test_unknown_roles_and_bad_subjects_are_refused(client: TestClient, body: Any) -> None:
    response = _sign_in(client, **body)

    assert response.status_code == 422
    assert error(response)["code"] == "invalid_request"


def test_signing_in_changes_nothing(client: TestClient, db: Session) -> None:
    response = _sign_in(client)

    assert response.status_code == 200
    assert db.execute(select(func.count()).select_from(AuditEntry)).scalar_one() == 0


def test_sign_in_offers_exactly_the_roles_of_the_permission_table() -> None:
    assert set(get_args(RoleName)) == set(ROLE_PERMISSIONS)


# --- roles that may not be held together (ADR 0014) -----------------------------------

PAIRS = list(combinations(sorted(ROLE_PERMISSIONS), 2))
CONFLICTING = [pair for pair in PAIRS if conflicting_roles(frozenset(pair))]
COMPATIBLE = [pair for pair in PAIRS if not conflicting_roles(frozenset(pair))]


def test_the_conflicting_pairs_are_the_officer_with_every_other_role() -> None:
    others = sorted(set(ROLE_PERMISSIONS) - {"verifier"})

    assert [(role, "verifier") for role in others] == CONFLICTING


@pytest.mark.parametrize("pair", CONFLICTING, ids="+".join)
def test_roles_that_may_not_be_held_together_get_no_token(
    client: TestClient, pair: tuple[str, str]
) -> None:
    """The refusal is the one the API gives such a token on every route: no token is handed
    out that every route would refuse."""
    on_a_route = client.get("/v1/taxonomies", headers=bearer("officer-m", *pair))

    response = _sign_in(client, subject="officer-m", roles=list(pair))

    assert response.status_code == 403
    assert error(response) == error(on_a_route)
    assert error(response)["code"] == "role_conflict"
    assert "token" not in response.text


@pytest.mark.parametrize("pair", COMPATIBLE, ids="+".join)
def test_roles_that_may_be_held_together_get_a_token(
    client: TestClient, pair: tuple[str, str]
) -> None:
    response = _sign_in(client, subject="someone", roles=list(pair))

    assert response.status_code == 200


@pytest.mark.parametrize("role", sorted(ROLE_PERMISSIONS))
def test_every_role_alone_gets_a_token_the_api_accepts(client: TestClient, role: str) -> None:
    token = data(_sign_in(client, subject="someone", roles=[role]))["token"]

    response = client.get("/v1/taxonomies", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200 or error(response)["code"] == "forbidden"


def test_a_refused_sign_in_is_one_access_log_warning_and_changes_nothing(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        _sign_in(client, subject="officer-m", roles=["verifier", "auditor"])

    messages = [record.getMessage() for record in caplog.records]
    (warning,) = [record.__dict__ for record in caplog.records if record.levelno >= logging.WARNING]
    assert (warning["msg"], warning["status"], warning["code"]) == (
        "access_denied",
        403,
        "role_conflict",
    )
    assert warning["roles"] == ["auditor", "verifier"]
    assert "dev_sign_in" not in messages
    assert db.execute(select(func.count()).select_from(AuditEntry)).scalar_one() == 0


def test_a_refused_sign_in_does_not_echo_the_input(client: TestClient) -> None:
    response = _sign_in(client, roles=["secret-looking-role"])

    assert "secret-looking-role" not in response.text


@pytest.mark.parametrize(
    ("env", "auth", "opted_in", "mounted"),
    [
        ("development", {"auth_mode": "dev"}, True, True),
        ("development", {"auth_mode": "dev"}, False, False),
        ("development", OIDC, True, False),
        ("development", OIDC, False, False),
        ("production", OIDC, False, False),
    ],
    ids=["dev-dev-on", "dev-dev-off", "dev-oidc-on", "dev-oidc-off", "prod-oidc-off"],
)
def test_sign_in_route_exists_only_when_opted_in_with_development_sign_in(
    env: str, auth: dict[str, Any], opted_in: bool, mounted: bool
) -> None:
    database = {"database_url": "postgresql://portorium@db.invalid/portorium"}
    extra = database if env == "production" else {}
    app = create_app(make_settings(env=env, dev_sign_in=opted_in, **auth, **extra))
    client = TestClient(app)

    response = client.post(SIGN_IN, json={"subject": "admin-a", "roles": ["risk_admin"]})
    config = client.get("/v1/console/config")

    assert (response.status_code == 200) is mounted
    if not mounted:
        assert (response.status_code, error(response)["code"]) == (404, "not_found")
    assert (SIGN_IN in app.openapi()["paths"]) is mounted
    assert (config.status_code, data(config)) == (200, {"dev_sign_in": mounted})


def test_a_warning_says_so_at_startup_when_development_sign_in_is_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="portorium.main"):
        create_app(make_settings(dev_sign_in=True))
        create_app(make_settings(dev_sign_in=False))

    warnings = [record for record in caplog.records if record.getMessage() == "dev_sign_in_enabled"]
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING


def test_console_config_needs_no_token_and_tells_nothing_else(client: TestClient) -> None:
    response = client.get("/v1/console/config")

    assert response.status_code == 200
    assert response.json() == {"data": {"dev_sign_in": True}, "error": None, "meta": None}
