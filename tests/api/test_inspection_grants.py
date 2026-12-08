"""Inspections and reports work under a database role that owns nothing and has only the
documented grants.

The service should run as such a role (``SECURITY.md``): the triggers bind it, and it cannot
remove them. Opening locks a decision row (``SELECT ... FOR NO KEY UPDATE``), which PostgreSQL
allows only with ``UPDATE`` on a column of ``decisions``; the triggers still refuse any update.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import DBAPIError

from portorium.db import create_db_engine
from tests.conftest import build_app
from tests.inspections_support import (
    OFFICER,
    OPENING,
    OTHER_OFFICER,
    act,
    decide,
    in_force,
    opened,
    send,
)
from tests.reports_support import ready, revise, sign
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, TEST_DATABASE_URL, data, make_settings

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

ROLE = "portorium_service_test"
READS = (
    "decisions",
    "policy_versions",
    "taxonomy_versions",
    "settings_versions",
    "audit_log",
    "audit_head",
    "inspections",
    "inspection_events",
    "inspection_reports",
)
GRANTS = (
    f"GRANT USAGE ON SCHEMA public TO {ROLE}",
    f"GRANT SELECT ON {', '.join(READS)} TO {ROLE}",
    f"GRANT INSERT ON audit_log, inspections, inspection_events, inspection_reports TO {ROLE}",
    f"GRANT UPDATE ON audit_head, inspections TO {ROLE}",
)
LOCK_GRANT = f"GRANT UPDATE (id) ON decisions TO {ROLE}"
"""What ``FOR NO KEY UPDATE`` on a decision needs."""


def _as_role(engine: Engine) -> None:
    def switch(connection: Any, record: Any) -> None:
        connection.execute(f"SET ROLE {ROLE}")
        connection.commit()

    event.listen(engine, "connect", switch)


@pytest.fixture
def grants(engine: Engine) -> Iterator[list[str]]:
    """A role that owns nothing; the test chooses its grants. Dropped afterwards."""
    granted: list[str] = []
    with engine.begin() as connection:
        connection.execute(text(f"DROP ROLE IF EXISTS {ROLE}"))
        connection.execute(text(f"CREATE ROLE {ROLE} NOLOGIN"))
    yield granted
    with engine.begin() as connection:
        connection.execute(text(f"DROP OWNED BY {ROLE}"))
        connection.execute(text(f"DROP ROLE {ROLE}"))


@pytest.fixture
def restricted(grants: list[str], engine: Engine) -> Iterator[TestClient]:
    app = build_app(make_settings())
    app.state.engine.dispose()
    assert TEST_DATABASE_URL is not None
    restricted_engine = create_db_engine(TEST_DATABASE_URL)
    _as_role(restricted_engine)
    app.state.engine = restricted_engine
    app.state.session_factory.configure(bind=restricted_engine)
    with TestClient(app) as client:
        yield client
    restricted_engine.dispose()


def _grant(engine: Engine, *statements: str) -> None:
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))


def test_the_documented_grants_are_enough_to_open_start_and_write(
    client: TestClient, engine: Engine, restricted: TestClient
) -> None:
    in_force(client)
    waiting = [decide(client, declaration_id=f"D-{n}") for n in range(2)]
    _grant(engine, *GRANTS, LOCK_GRANT)

    started = restricted.post("/v1/inspections/next", headers=OFFICER)
    direct = restricted.post(
        f"/v1/decisions/{waiting[1]['id']}/inspection", json=OPENING, headers=OTHER_OFFICER
    )
    written = send(restricted, data(started), {"kind": "time_note_added", "note": "Started."})
    paused = act(restricted, data(written), "pause")
    taken = act(restricted, data(paused), "take-over", OTHER_OFFICER, reason="Covering.")
    read = restricted.get(f"/v1/inspections/{data(direct)['id']}", headers=OFFICER)

    statuses = [r.status_code for r in (started, direct, written, paused, taken, read)]
    assert statuses == [201, 201, 200, 200, 200, 200]
    assert data(restricted.get("/v1/inspections", headers=OFFICER)) == []


def test_the_documented_grants_are_enough_to_sign_revise_read_and_verify(
    client: TestClient, engine: Engine, restricted: TestClient
) -> None:
    in_force(client)
    inspection = ready(client, opened(client, decide(client)["id"]))
    _grant(engine, *GRANTS, LOCK_GRANT)

    signed = sign(restricted, inspection)
    revised = revise(restricted, data(signed), OTHER_OFFICER)
    read = restricted.get(f"/v1/reports/{data(signed)['id']}", headers=OFFICER)
    verified = restricted.post(f"/v1/reports/{data(signed)['id']}/verify", headers=OFFICER)

    statuses = [r.status_code for r in (signed, revised, read, verified)]
    assert statuses == [201, 201, 200, 200]
    assert data(verified)["status"] == "reproduced"


def test_without_update_on_a_column_of_decisions_the_lock_is_refused(
    client: TestClient, engine: Engine, restricted: TestClient
) -> None:
    in_force(client)
    decision = decide(client)
    _grant(engine, *GRANTS)

    response = restricted.post(
        f"/v1/decisions/{decision['id']}/inspection", json=OPENING, headers=OFFICER
    )

    assert response.status_code == 500
    assert data(client.get("/v1/inspections", headers=OFFICER)) != []


def test_the_role_still_cannot_change_a_decision(
    client: TestClient, engine: Engine, grants: list[str]
) -> None:
    in_force(client)
    decide(client)
    _grant(engine, *GRANTS, LOCK_GRANT)

    with engine.connect() as connection:
        connection.execute(text(f"SET ROLE {ROLE}"))
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("UPDATE decisions SET id = id"))
        connection.rollback()
