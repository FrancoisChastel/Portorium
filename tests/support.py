"""Helpers shared by the service-layer tests."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from portorium.auth.tokens import issue_dev_token
from portorium.settings import Settings
from tests.factories import (
    SEED,
    SEED_ID,
    comparison,
    policy_payload,
    settings_payload,
    taxonomy_payload,
)

TEST_DATABASE_URL = os.environ.get("PORTORIUM_TEST_DATABASE_URL") or None
"""Set it to a PostgreSQL URL to run the database-backed tests there instead of SQLite."""
DATABASE_URL = TEST_DATABASE_URL or "sqlite://"
ON_POSTGRES = TEST_DATABASE_URL is not None

POSTGRES_ONLY_REASON = "needs PORTORIUM_TEST_DATABASE_URL (PostgreSQL)"

DEV_SECRET = "dev-secret-for-tests-0123456789abcdef"
PUBLIC_URL = "http://core.test"
SIGNING_KEY_PEM = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    .decode()
)
"""Generated once per test run; generating a key for every test would dominate the run time."""


def settings_values(**overrides: Any) -> dict[str, Any]:
    """Every field is set explicitly so the developer's environment cannot leak in."""
    base: dict[str, Any] = {
        "env": "development",
        "database_url": DATABASE_URL,
        "auth_mode": "dev",
        "oidc_issuer": None,
        "oidc_audience": None,
        "oidc_jwks_url": None,
        "oidc_roles_claim": "roles",
        "oidc_office_claim": "office",
        "dev_auth_secret": DEV_SECRET,
        "sampling_seed": SEED.decode(),
        "sampling_seed_id": SEED_ID,
        "signing_key_pem": SIGNING_KEY_PEM,
        "report_retired_keys": None,
        "report_lost_key_ids": [],
        "public_url": PUBLIC_URL,
        "plugin_allowed_hosts": [],
        "plugin_token_ttl_seconds": 900,
        "max_request_bytes": 1_000_000,
        "document_reference_schemes": "https,urn",
    }
    return base | overrides


def make_settings(**overrides: Any) -> Settings:
    return Settings(**settings_values(**overrides))


TEST_TOKEN_TTL_SECONDS = 86_400
"""Many tokens are minted when the test modules are imported. On a loaded machine the tests can
start minutes later, so they must outlive the whole run. Tests of expiry mint their own tokens."""


def bearer(subject: str, *roles: str) -> dict[str, str]:
    """Authorization header for a development token."""
    token = issue_dev_token(make_settings(), subject, list(roles), TEST_TOKEN_TTL_SECONDS)
    return {"Authorization": f"Bearer {token}"}


def bearer_at(office: str, subject: str, *roles: str) -> dict[str, str]:
    """Authorization header for a development token scoped to ``office``."""
    token = issue_dev_token(
        make_settings(), subject, list(roles), TEST_TOKEN_TTL_SECONDS, office=office
    )
    return {"Authorization": f"Bearer {token}"}


AUTHOR = bearer("author-ann", "rule_author")
OTHER_AUTHOR = bearer("author-abe", "rule_author")
APPROVER = bearer("approver-bo", "rule_approver")
ADMIN = bearer("admin-cy", "risk_admin")
OTHER_ADMIN = bearer("admin-di", "risk_admin")
AUDITOR = bearer("auditor-eve", "auditor")
INTEGRATOR = bearer("connector-1", "integrator")
INSPECTING_CONNECTOR = bearer("connector-1", "integrator", "auditor")
"""Decides like a connector and may read the full decision; tests that assert on
the reasons use it. A plain integrator only ever sees the summary."""
VERIFIER = bearer("verifier-flo", "verifier")


def iso(days_from_now: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days_from_now)).isoformat()


def rule_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "title": "Footwear, chapter 64",
        "hypothesis": "Chapter 64 imports are frequently undervalued.",
        "expression": comparison("hs.chapter", "equals", "64"),
        "channel": "orange",
        "control_type": "documentary",
        "mandatory": False,
        "valid_from": iso(-1),
        "valid_until": iso(365),
        "scope_offices": [],
        "scope_flows": [],
        "legal_basis": None,
        "tags": ["valuation"],
    }
    return base | overrides


def data(response: Any) -> Any:
    """The ``data`` of a successful envelope; fails loudly on an error response."""
    body = response.json()
    assert body["error"] is None, body
    return body["data"]


def error(response: Any) -> dict[str, Any]:
    body = response.json()
    assert body["data"] is None, body
    assert body["meta"] is None, body
    assert set(body["error"]) == {"code", "message", "details"}, body
    result: dict[str, Any] = body["error"]
    return result


def draft_rule(client: TestClient, **content: Any) -> dict[str, Any]:
    response = client.post("/v1/rules", json=rule_payload(**content), headers=AUTHOR)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = data(response)
    return result


def submit_rule(client: TestClient, rule: dict[str, Any]) -> Any:
    path = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}/submit"
    return client.post(path, headers=AUTHOR)


def approve_rule(client: TestClient, rule: dict[str, Any]) -> Any:
    path = f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}/approve"
    return client.post(path, headers=APPROVER)


def active_rule(client: TestClient, **content: Any) -> dict[str, Any]:
    """A rule written by ``author-ann`` and approved by ``approver-bo``."""
    rule = draft_rule(client, **content)
    assert submit_rule(client, rule).status_code == 200
    response = approve_rule(client, rule)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = data(response)
    return result


def active_policy(client: TestClient, **overrides: Any) -> dict[str, Any]:
    """A policy written by ``admin-cy`` and approved by ``admin-di``."""
    created = client.post("/v1/policies", json=policy_payload(**overrides), headers=ADMIN)
    assert created.status_code == 201, created.text
    version = data(created)["version"]
    approved = client.post(f"/v1/policies/{version}/approve", headers=OTHER_ADMIN)
    assert approved.status_code == 200, approved.text
    result: dict[str, Any] = data(approved)
    return result


def manifest_payload(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "ml-scorer",
        "name": "ML scorer",
        "version": "1.2.0",
        "kind": "signal_provider",
        "base_url": "http://ml-scorer.test",
        "signals": ["p_fraud"],
        "timeout_ms": 500,
    }
    return base | overrides


def enabled_plugin(client: TestClient, **overrides: Any) -> dict[str, Any]:
    """A plugin registered and enabled by ``admin-cy``."""
    created = client.post("/v1/plugins", json=manifest_payload(**overrides), headers=ADMIN)
    assert created.status_code == 201, created.text
    plugin_id = data(created)["id"]
    enabled = client.post(
        f"/v1/plugins/{plugin_id}/enable", json={"reason": "evaluated"}, headers=ADMIN
    )
    assert enabled.status_code == 200, enabled.text
    result: dict[str, Any] = data(enabled)
    return result


PROTECTED_TABLES = (
    "audit_log",
    "decisions",
    "rule_versions",
    "policy_versions",
    "taxonomy_versions",
    "settings_versions",
    "rule_sets",
    "decision_facts",
    "decision_rule_hits",
    "decision_signal_scores",
    "inspections",
    "inspection_events",
    "inspection_reports",
)
"""Tables whose rows PostgreSQL triggers refuse to change or remove."""


def set_triggers(session_or_connection: Any, *, enabled: bool) -> None:
    verb = "ENABLE" if enabled else "DISABLE"
    for table in PROTECTED_TABLES:
        session_or_connection.execute(text(f"ALTER TABLE {table} {verb} TRIGGER USER"))


@contextmanager
def tampering(session: Session) -> Iterator[None]:
    """Change protected rows the way someone who owns the tables could.

    On PostgreSQL the triggers that protect them have to be switched off
    first; the change is committed on exit.
    """
    postgres = session.get_bind().dialect.name == "postgresql"
    if postgres:
        set_triggers(session, enabled=False)
    yield
    if postgres:
        set_triggers(session, enabled=True)
    session.commit()


def rule_row(version: int, status: str, **overrides: Any) -> Any:
    """A rule version row, for tests that write to the table directly."""
    from portorium.db import utcnow
    from portorium.rules.orm import RuleVersion

    columns: dict[str, Any] = {
        "rule_id": "R-0000000001",
        "version": version,
        "title": "t",
        "hypothesis": "h",
        "expression": comparison("hs.chapter", "equals", "64"),
        "channel": "orange",
        "control_type": "documentary",
        "mandatory": True,
        "valid_from": utcnow(),
        "valid_until": None,
        "scope_offices": [],
        "scope_flows": [],
        "tags": [],
        "status": status,
        "created_by": "author",
        "created_at": utcnow(),
    }
    return RuleVersion(**(columns | overrides))


def policy_row(status: str) -> Any:
    from portorium.db import utcnow
    from portorium.decisions.policy_orm import PolicyVersion

    return PolicyVersion(
        document=policy_payload(), status=status, created_by="admin", created_at=utcnow()
    )


def taxonomy_row(status: str) -> Any:
    """A taxonomy version row; one that has left draft carries its review, as the service
    writes it."""
    from portorium.db import utcnow
    from portorium.outcomes.taxonomy_orm import TaxonomyVersion

    reviewed = status != "draft"
    return TaxonomyVersion(
        document=taxonomy_payload(),
        status=status,
        created_by="admin",
        created_at=utcnow(),
        reviewed_by="reviewer" if reviewed else None,
        reviewed_at=utcnow() if reviewed else None,
        review_comment="reviewed" if reviewed else None,
    )


def settings_row(status: str) -> Any:
    """A settings version row; one that has left draft carries its review, as the service
    writes it."""
    from portorium.configuration.orm import SettingsVersion
    from portorium.db import utcnow

    reviewed = status != "draft"
    return SettingsVersion(
        document=settings_payload(),
        status=status,
        created_by="admin",
        created_at=utcnow(),
        reviewed_by="reviewer" if reviewed else None,
        reviewed_at=utcnow() if reviewed else None,
        review_comment="reviewed" if reviewed else None,
    )


_REVIEWED_FIRST = {"superseded": 0, "rejected": 1, "active": 2, "draft": 3}
"""The order in which ``add_versions`` reviews its versions, so that no two are active at once."""


def add_versions(session: Session, row: Callable[[str], Any], statuses: Sequence[str]) -> list[Any]:
    """Store policy, taxonomy or settings versions with ``statuses``, numbered in that order.

    Each is created as a draft and then reviewed by someone else, the only way
    the database accepts them: a superseded version is approved, then
    superseded. ``row`` is ``policy_row``, ``taxonomy_row`` or ``settings_row``.
    """
    versions = [row("draft") for _ in statuses]
    session.add_all(versions)
    session.flush()
    review_versions(session, versions, statuses)
    return versions


def review_versions(session: Session, versions: Sequence[Any], statuses: Sequence[str]) -> None:
    """Move stored drafts of policy, taxonomy or settings versions to ``statuses``, reviewed by
    someone other than their author, as ``add_versions`` does."""
    from portorium.db import utcnow

    for version, status in sorted(zip(versions, statuses, strict=True), key=_review_order):
        if status == "draft":
            continue
        version.status = "rejected" if status == "rejected" else "active"
        version.reviewed_by, version.reviewed_at, version.review_comment = (
            "reviewer",
            utcnow(),
            "reviewed",
        )
        session.flush()
        if status == "superseded":
            version.status = "superseded"
            session.flush()


def _review_order(pair: tuple[Any, str]) -> int:
    return _REVIEWED_FIRST[pair[1]]


_RULE_STEPS: dict[str, tuple[str, ...]] = {
    "draft": (),
    "in_review": ("in_review",),
    "rejected": ("in_review", "rejected"),
    "active": ("in_review", "active"),
    "paused": ("in_review", "active", "paused"),
    "superseded": ("in_review", "active", "superseded"),
    "retired": ("in_review", "active", "retired"),
}
"""The moves that bring a new rule version to each status, as the rule lifecycle makes them."""
_RULE_STORED_FIRST = {
    "rejected": 0,
    "superseded": 0,
    "retired": 0,
    "active": 1,
    "paused": 1,
    "in_review": 2,
    "draft": 2,
}
"""The order in which ``add_rule_versions`` stores its versions, so that a rule never has two
versions open or two published at once."""


def add_rule_version(session: Session, version: int, status: str, **overrides: Any) -> Any:
    """Store a rule version with ``status`` the only way the database accepts it: inserted as a
    draft (``rule_row``), submitted by its author, then reviewed by ``reviewer``."""
    from portorium.db import utcnow

    rule = rule_row(version, "draft", **overrides)
    session.add(rule)
    session.flush()
    for step in _RULE_STEPS[status]:
        rule.status = step
        if step == "in_review":
            rule.submitted_by, rule.submitted_at = rule.created_by, utcnow()
        elif step in {"active", "rejected"} and rule.reviewed_by is None:
            rule.reviewed_by, rule.reviewed_at, rule.review_comment = (
                "reviewer",
                utcnow(),
                "reviewed",
            )
        session.flush()
    return rule


def add_rule_versions(session: Session, statuses: Sequence[str]) -> list[Any]:
    """Store versions 1, 2, ... of one rule with ``statuses``, as ``add_rule_version`` does."""
    numbered = sorted(enumerate(statuses, start=1), key=lambda pair: _RULE_STORED_FIRST[pair[1]])
    stored = {version: add_rule_version(session, version, status) for version, status in numbered}
    return [stored[version] for version in sorted(stored)]
