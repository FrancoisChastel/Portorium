"""Races that only a real database with several connections can show.

SQLite in memory shares one connection between threads, so these run on
PostgreSQL only.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.orm import AuditEntry
from portorium.decisions.orm import Decision
from tests.factories import declaration_payload
from tests.support import (
    ADMIN,
    INTEGRATOR,
    ON_POSTGRES,
    OTHER_ADMIN,
    POSTGRES_ONLY_REASON,
    active_policy,
    data,
)

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

WRITERS = 8
ENTRIES_EACH = 10


def test_concurrent_writers_extend_one_unbroken_chain(engine: Engine) -> None:
    start = threading.Barrier(WRITERS)

    def write(writer: int) -> None:
        start.wait(timeout=10)
        for n in range(ENTRIES_EACH):
            with Session(engine) as session:
                audit.append(session, f"writer-{writer}", "rule.created", "rule", f"R-{n}", {})
                session.commit()

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        list(pool.map(write, range(WRITERS)))

    with Session(engine) as session:
        status = audit.verify(session)
        sequence = list(session.execute(select(AuditEntry.seq).order_by(AuditEntry.seq)).scalars())
    assert status == audit.ChainStatus(True, WRITERS * ENTRIES_EACH, None)
    assert sequence == list(range(1, WRITERS * ENTRIES_EACH + 1))


def test_concurrent_requests_for_one_declaration_produce_one_decision(
    app: FastAPI, client: TestClient, db: Session
) -> None:
    active_policy(client)
    start = threading.Barrier(WRITERS)

    def decide(_: int) -> tuple[int, str]:
        start.wait(timeout=10)
        response = TestClient(app).post(
            "/v1/decisions", json=declaration_payload(), headers=INTEGRATOR
        )
        return response.status_code, data(response)["id"]

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        outcomes = list(pool.map(decide, range(WRITERS)))

    statuses = sorted(status for status, _ in outcomes)
    created = select(AuditEntry).where(AuditEntry.action == "decision.created")
    assert statuses == [200] * (WRITERS - 1) + [201]
    assert len({decision_id for _, decision_id in outcomes}) == 1
    assert len(db.execute(select(Decision)).all()) == 1
    assert len(db.execute(created).all()) == 1
    assert audit.verify(db).valid is True


def test_concurrent_approvals_leave_a_single_active_policy(
    app: FastAPI, client: TestClient
) -> None:
    from tests.factories import policy_payload

    versions = [
        data(client.post("/v1/policies", json=policy_payload(), headers=ADMIN))["version"]
        for _ in range(WRITERS)
    ]
    start = threading.Barrier(WRITERS)

    def approve(version: int) -> int:
        start.wait(timeout=10)
        response = TestClient(app).post(f"/v1/policies/{version}/approve", headers=OTHER_ADMIN)
        status: int = response.status_code
        return status

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        statuses = list(pool.map(approve, versions))

    policies = data(client.get("/v1/policies", headers=ADMIN))
    assert set(statuses) <= {200, 409}
    assert statuses.count(200) >= 1
    assert [policy["status"] for policy in policies].count("active") == 1
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True


def test_concurrent_approvals_leave_a_single_active_taxonomy(
    app: FastAPI, client: TestClient
) -> None:
    from tests.factories import taxonomy_payload

    versions = [
        data(client.post("/v1/taxonomies", json=taxonomy_payload(), headers=ADMIN))["version"]
        for _ in range(WRITERS)
    ]
    start = threading.Barrier(WRITERS)

    def approve(version: int) -> int:
        start.wait(timeout=10)
        response = TestClient(app).post(f"/v1/taxonomies/{version}/approve", headers=OTHER_ADMIN)
        status: int = response.status_code
        return status

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        statuses = list(pool.map(approve, versions))

    taxonomies = data(client.get("/v1/taxonomies", headers=ADMIN))
    assert set(statuses) <= {200, 409}
    assert statuses.count(200) >= 1
    assert [taxonomy["status"] for taxonomy in taxonomies].count("active") == 1
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True


def test_concurrent_approvals_leave_a_single_active_settings_version(
    app: FastAPI, client: TestClient
) -> None:
    from tests.factories import settings_payload

    versions = [
        data(client.post("/v1/settings", json=settings_payload(), headers=ADMIN))["version"]
        for _ in range(WRITERS)
    ]
    start = threading.Barrier(WRITERS)

    def approve(version: int) -> int:
        start.wait(timeout=10)
        response = TestClient(app).post(f"/v1/settings/{version}/approve", headers=OTHER_ADMIN)
        status: int = response.status_code
        return status

    with ThreadPoolExecutor(max_workers=WRITERS) as pool:
        statuses = list(pool.map(approve, versions))

    listed = data(client.get("/v1/settings", headers=ADMIN))
    assert set(statuses) <= {200, 409}
    assert statuses.count(200) >= 1
    assert [summary["status"] for summary in listed].count("active") == 1
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True
