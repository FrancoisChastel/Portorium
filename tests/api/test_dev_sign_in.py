from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, get_args

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.auth.dev_sign_in import RoleName
from portorium.auth.permissions import ROLE_PERMISSIONS
from portorium.main import create_app
from tests.support import data, error, make_settings

SIGN_IN = "/v1/dev/sign-in"
OIDC = {
    "auth_mode": "oidc",
    "oidc_issuer": "https://idp.test",
    "oidc_audience": "portorium",
    "oidc_jwks_url": "https://idp.test/certs",
    "dev_auth_secret": None,
}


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


def test_a_refused_sign_in_does_not_echo_the_input(client: TestClient) -> None:
    response = _sign_in(client, roles=["secret-looking-role"])

    assert "secret-looking-role" not in response.text


@pytest.mark.parametrize(
    "overrides",
    [
        OIDC,
        {
            **OIDC,
            "env": "production",
            "database_url": "postgresql://portorium@db.invalid/portorium",
        },
    ],
    ids=["development-with-oidc", "production"],
)
def test_sign_in_route_does_not_exist_without_development_sign_in(
    overrides: dict[str, Any],
) -> None:
    app = create_app(make_settings(**overrides))

    response = TestClient(app).post(SIGN_IN, json={"subject": "admin-a", "roles": ["risk_admin"]})

    assert response.status_code == 404
    assert error(response)["code"] == "not_found"
    assert SIGN_IN not in app.openapi()["paths"]
