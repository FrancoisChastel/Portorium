"""Where a declaration is: one rule on every route.

A declaration is at the office of its latest decided version: an amendment that names another
office moves it there. The waiting list, "start next", direct opening, reading and searching
declarations and reading decisions all follow that rule. An inspection already being drafted stays
with its owner, at the office it was opened at.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from tests.inspections_support import ANYWHERE, ELSEWHERE, OFFICER, decide, in_force, opened
from tests.support import data, error, tampering


def _waiting(client: TestClient, headers: dict[str, str]) -> list[str]:
    response = client.get("/v1/inspections", params={"status": "waiting"}, headers=headers)
    assert response.status_code == 200, response.text
    return [item["declaration_id"] for item in data(response)]


def _found(client: TestClient, headers: dict[str, str]) -> list[str]:
    response = client.get("/v1/declarations", params={"q": "D"}, headers=headers)
    assert response.status_code == 200, response.text
    return [item["declaration_id"] for item in data(response)]


@pytest.fixture
def moved(client: TestClient) -> dict[str, Any]:
    """D-1 is sent to control at NBO, then amended to be lodged at MSA."""
    in_force(client)
    first = decide(client, declaration_id="D-1")
    second = decide(client, declaration_id="D-1", version=2, office="MSA")
    return {"first": first, "second": second}


def test_a_declaration_that_moved_waits_at_its_new_office_only(
    client: TestClient, moved: dict[str, Any]
) -> None:
    assert _waiting(client, OFFICER) == []
    assert _waiting(client, ELSEWHERE) == ["D-1"]
    assert _waiting(client, ANYWHERE) == ["D-1"]


def test_it_is_read_and_found_at_its_new_office_only(
    client: TestClient, moved: dict[str, Any]
) -> None:
    old = client.get("/v1/declarations/D-1", headers=OFFICER)

    assert (old.status_code, error(old)["code"]) == (404, "not_found")
    assert data(client.get("/v1/declarations/D-1", headers=ELSEWHERE))["office"] == "MSA"
    assert (_found(client, OFFICER), _found(client, ELSEWHERE)) == ([], ["D-1"])


def test_start_next_finds_nothing_at_the_old_office_and_opens_it_at_the_new_one(
    client: TestClient, moved: dict[str, Any]
) -> None:
    old = client.post("/v1/inspections/next", headers=OFFICER)
    new = client.post("/v1/inspections/next", headers=ELSEWHERE)

    assert (old.status_code, error(old)["code"]) == (404, "nothing_waiting")
    assert new.status_code == 201, new.text
    assert (data(new)["declaration_id"], data(new)["office"]) == ("D-1", "MSA")


def test_opening_it_directly_is_for_its_new_office(
    client: TestClient, moved: dict[str, Any]
) -> None:
    reason = {"reason": "declarant_present"}
    path = f"/v1/decisions/{moved['first']['id']}/inspection"

    old = client.post(path, json=reason, headers=OFFICER)
    new = client.post(path, json=reason, headers=ELSEWHERE)

    assert (old.status_code, error(old)["code"]) == (403, "outside_office")
    assert new.status_code == 201, new.text


def test_a_declaration_that_moved_in_waits_in_its_turn(client: TestClient) -> None:
    """It waits since its first controlled version, wherever that version was lodged."""
    in_force(client)
    decide(client, declaration_id="D-0", office="MSA")
    decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-2", office="MSA")
    decide(client, declaration_id="D-1", version=2, office="MSA")

    page = client.get(
        "/v1/inspections", params={"status": "waiting", "limit": 2}, headers=ELSEWHERE
    )

    assert _waiting(client, ELSEWHERE) == ["D-0", "D-1", "D-2"]
    assert [item["declaration_id"] for item in data(page)] == ["D-0", "D-1"]
    assert page.json()["meta"]["total"] == 3


def test_a_declaration_that_moved_back_waits_where_it_now_is(client: TestClient) -> None:
    in_force(client)
    decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-1", version=2, office="MSA")
    decide(client, declaration_id="D-1", version=3, office="NBO")

    assert (_waiting(client, OFFICER), _waiting(client, ELSEWHERE)) == (["D-1"], [])


def test_an_inspection_being_drafted_stays_with_its_owner_when_the_declaration_moves(
    client: TestClient,
) -> None:
    in_force(client)
    inspection = opened(client, decide(client, declaration_id="D-1")["id"])
    decide(client, declaration_id="D-1", version=2, office="MSA")
    path = f"/v1/inspections/{inspection['id']}"

    owner = client.get(path, headers=OFFICER)
    others = client.get(path, headers=ELSEWHERE)
    listed = data(client.get("/v1/inspections", params={"status": "open"}, headers=OFFICER))
    read = data(client.get("/v1/declarations/D-1", headers=ELSEWHERE))

    assert owner.status_code == 200, owner.text
    assert (others.status_code, error(others)["code"]) == (404, "not_found")
    assert [item["declaration_id"] for item in listed] == ["D-1"]
    assert (read["inspection"]["status"], read["inspection"]["owner"]) == ("open", "officer-flo")


def test_one_declaration_that_cannot_be_opened_never_blocks_its_offices_queue(
    client: TestClient, db: Session
) -> None:
    """The oldest declaration's stored snapshot no longer reads: "start next" passes it over,
    serves the next one, and says nothing is waiting once only that one is left."""
    in_force(client)
    broken = decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-2")
    with tampering(db):
        db.execute(
            update(Decision)
            .where(Decision.id == broken["id"])
            .values(declaration={"office": "NBO", "declaration_id": "D-1"})
        )

    served = client.post("/v1/inspections/next", headers=OFFICER)
    then = client.post("/v1/inspections/next", headers=OFFICER)

    assert served.status_code == 201, served.text
    assert data(served)["declaration_id"] == "D-2"
    assert (then.status_code, error(then)["code"]) == (404, "nothing_waiting")
