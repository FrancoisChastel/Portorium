"""Races between officers, which only a real database with several connections can show."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.inspections.orm import Inspection, InspectionEvent
from tests.inspections_support import OFFICER, OPENING, decide, in_force, opened
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, bearer_at, data

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

OFFICERS = 8


def _together(app: FastAPI, calls: int, request: Callable[[TestClient, int], Any]) -> list[Any]:
    """Run ``request`` from ``calls`` threads released at the same moment."""
    start = threading.Barrier(calls)

    def run(n: int) -> Any:
        client = TestClient(app)
        start.wait(timeout=10)
        return request(client, n)

    with ThreadPoolExecutor(max_workers=calls) as pool:
        return list(pool.map(run, range(calls)))


def _officer(n: int) -> dict[str, str]:
    return bearer_at("NBO", f"officer-{n}", "verifier")


@pytest.mark.parametrize(
    ("waiting", "amended"),
    [(OFFICERS, False), (OFFICERS // 2, False), (OFFICERS // 2, True)],
    ids=["as-many", "fewer", "amended"],
)
def test_two_officers_starting_at_once_never_get_the_same_declaration(
    app: FastAPI, client: TestClient, db: Session, waiting: int, amended: bool
) -> None:
    in_force(client)
    for n in range(waiting):
        decide(client, declaration_id=f"D-{n:03d}")
        if amended:
            decide(client, declaration_id=f"D-{n:03d}", version=2)

    responses = _together(
        app, OFFICERS, lambda c, n: c.post("/v1/inspections/next", headers=_officer(n))
    )

    started = [data(response) for response in responses if response.status_code == 201]
    others = {response.status_code for response in responses if response.status_code != 201}
    assert len(started) == waiting
    assert len({item["declaration_id"] for item in started}) == waiting
    assert {item["declaration_version"] for item in started} == {2 if amended else 1}
    assert others <= {404}
    counted = db.execute(select(func.count()).select_from(Inspection)).scalar_one()
    assert counted == waiting
    assert data(client.get("/v1/inspections", headers=OFFICER)) == []


def test_direct_openings_and_start_next_of_one_declaration_at_once_open_it_once(
    app: FastAPI, client: TestClient, db: Session
) -> None:
    """Both routes lock the same row of the declaration: its first controlled version."""
    in_force(client)
    first = decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-1", version=2)

    def open_it(c: TestClient, n: int) -> Any:
        if n % 2:
            return c.post("/v1/inspections/next", headers=_officer(n))
        path = f"/v1/decisions/{first['id']}/inspection"
        return c.post(path, json=OPENING, headers=_officer(n))

    responses = _together(app, OFFICERS, open_it)

    assert sorted(response.status_code for response in responses).count(201) == 1
    assert {r.json()["error"]["code"] for r in responses if r.is_error} <= {
        "inspection_exists",
        "nothing_waiting",
    }
    assert db.execute(select(func.count()).select_from(Inspection)).scalar_one() == 1


def test_officers_opening_one_decision_at_once_get_one_inspection(
    app: FastAPI, client: TestClient, db: Session
) -> None:
    in_force(client)
    decision = decide(client)

    responses = _together(
        app,
        OFFICERS,
        lambda c, n: c.post(
            f"/v1/decisions/{decision['id']}/inspection", json=OPENING, headers=_officer(n)
        ),
    )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [201] + [409] * (OFFICERS - 1)
    codes = {response.json()["error"]["code"] for response in responses if response.is_error}
    assert codes == {"inspection_exists"}
    assert db.execute(select(func.count()).select_from(Inspection)).scalar_one() == 1


def test_two_tabs_writing_at_once_one_wins_and_the_others_must_reload(
    app: FastAPI, client: TestClient, db: Session
) -> None:
    in_force(client)
    inspection = opened(client, decide(client)["id"])
    path = f"/v1/inspections/{inspection['id']}/events"

    def write(c: TestClient, n: int) -> Any:
        event = {"kind": "time_note_added", "note": f"Tab {n}"}
        return c.post(path, json={"expected_sequence": 1, "event": event}, headers=OFFICER)

    responses = _together(app, OFFICERS, write)

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [200] + [409] * (OFFICERS - 1)
    assert {
        (response.json()["error"]["code"], response.json()["error"]["details"]["current_sequence"])
        for response in responses
        if response.is_error
    } == {("inspection_changed", 2)}
    events = db.execute(select(InspectionEvent.sequence).order_by(InspectionEvent.sequence))
    assert list(events.scalars()) == [1, 2]
    read = client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER)
    assert data(read)["sequence"] == 2
