"""An inspection is of a declaration: one waiting item per declaration, opened on its latest
version and guided by its controlling decision, with the reasons of every version.

A standing holds an amended version at every control its lower versions were given (ADR 0015), so
the latest version is the one followed, and the officer keeps the reasons of version 1. An
amendment can never lower the control an officer is told to perform, and the officer always works
on the current declaration. Opening a declaration directly, rather than with "start next", needs a
reason and is recorded (ADR 0013).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from tests.factories import line
from tests.inspections_support import (
    ELSEWHERE,
    OFFICER,
    active_settings,
    active_taxonomy,
    decide,
    opened,
)
from tests.support import active_policy, active_rule, data, error

GREEN = [line(1, hs_code="01012100")]


@pytest.fixture
def red_then_green(client: TestClient) -> list[dict[str, Any]]:
    """Version 1 hits a rule that sends it to red; version 2 is amended out of chapter 64."""
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    active_taxonomy(client)
    active_settings(client)
    return [
        decide(client, declaration_id="D-1"),
        decide(client, declaration_id="D-1", version=2, line_items=GREEN),
    ]


def _waiting(client: TestClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = data(client.get("/v1/inspections", headers=OFFICER))
    return items


def test_an_amendment_out_of_control_still_waits_with_the_strictest_outcome(
    client: TestClient, red_then_green: list[dict[str, Any]]
) -> None:
    (item,) = _waiting(client)

    assert (item["declaration_id"], item["declaration_version"]) == ("D-1", 2)
    assert item["decision_id"] == red_then_green[1]["id"]
    assert (item["channel"], item["control_type"]) == ("red", "physical")
    assert item["waiting_since"] == red_then_green[0]["decided_at"]


def test_it_is_opened_on_the_latest_version_which_carries_the_control_and_keeps_every_reason(
    client: TestClient, red_then_green: list[dict[str, Any]]
) -> None:
    _, latest = red_then_green

    inspection = data(client.post("/v1/inspections/next", headers=OFFICER))

    assert (inspection["decision_id"], inspection["declaration_version"]) == (latest["id"], 2)
    assert inspection["controlling_decision_id"] == latest["id"]
    instruction = inspection["decision"]
    assert (instruction["id"], instruction["channel"], instruction["control_type"]) == (
        latest["id"],
        "red",
        "physical",
    )
    rule, standing = instruction["reasons"]
    assert (rule["kind"], rule["from_version"]) == ("rule", 1)
    assert standing == {
        "kind": "standing",
        "since_version": 1,
        "key": "standing:1",
        "from_version": 2,
    }
    assert [check["reason"] for check in inspection["draft"]["reason_checks"]] == [rule["key"]]
    assert rule["key"] == f"rule:{rule['rule_id']}@{rule['version']}"
    assert [tick["item"] for tick in inspection["draft"]["checklist"]] == ["packages", "seals"]
    assert inspection["opening"] == {
        "via": "next",
        "reason": None,
        "note": None,
        "officer_initiated": False,
    }
    assert _waiting(client) == []


def test_opening_any_version_directly_opens_the_declaration_on_its_latest(
    client: TestClient, red_then_green: list[dict[str, Any]]
) -> None:
    first, latest = red_then_green

    inspection = opened(client, first["id"])
    again = client.post(
        f"/v1/decisions/{latest['id']}/inspection",
        json={"reason": "urgent_cargo"},
        headers=OFFICER,
    )

    assert (inspection["decision_id"], inspection["controlling_decision_id"]) == (
        latest["id"],
        latest["id"],
    )
    assert (again.status_code, error(again)["code"]) == (409, "inspection_exists")


def test_a_version_decided_while_the_inspection_is_open_is_reported(
    client: TestClient, red_then_green: list[dict[str, Any]]
) -> None:
    inspection = data(client.post("/v1/inspections/next", headers=OFFICER))
    decide(client, declaration_id="D-1", version=3, line_items=GREEN)

    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))

    (newer,) = [
        problem for problem in read["problems"] if problem["code"] == "newer_version_decided"
    ]
    assert newer["blocking"] is False
    assert "newer_version_decided" not in {problem["code"] for problem in read["blockers"]}
    assert read["declaration_version"] == 2


def test_a_declaration_waits_once_since_its_first_controlled_version(client: TestClient) -> None:
    active_policy(client)
    active_rule(client)
    active_taxonomy(client)
    active_settings(client)
    decide(client, declaration_id="D-A")
    decide(client, declaration_id="D-B")
    decide(client, declaration_id="D-A", version=2)

    items = _waiting(client)

    assert [(item["declaration_id"], item["declaration_version"]) for item in items] == [
        ("D-A", 2),
        ("D-B", 1),
    ]


# --- opening directly ----------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [None, {}, {"reason": "boredom"}, {"reason": "other"}, {"reason": "other", "note": " "}],
    ids=["no-body", "empty", "unknown-reason", "other-without-note", "blank-note"],
)
def test_opening_directly_needs_a_reason(
    client: TestClient, red_then_green: list[dict[str, Any]], body: Any
) -> None:
    path = f"/v1/decisions/{red_then_green[0]['id']}/inspection"

    response = client.post(path, json=body, headers=OFFICER)

    assert response.status_code == 422


def _opened_entries(db: Session) -> list[dict[str, Any]]:
    entries = db.execute(
        select(AuditEntry).where(AuditEntry.action == "inspection.opened").order_by(AuditEntry.seq)
    ).scalars()
    return [entry.details for entry in entries]


def test_the_audit_log_records_how_an_inspection_was_opened(
    client: TestClient, db: Session
) -> None:
    active_policy(client)
    active_rule(client)
    active_taxonomy(client)
    active_settings(client)
    waiting = decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-2")
    body = {"reason": "other", "note": "The declarant asked at the counter."}

    client.post(f"/v1/decisions/{waiting['id']}/inspection", json=body, headers=OFFICER)
    client.post("/v1/inspections/next", headers=OFFICER)

    direct, by_next = _opened_entries(db)
    assert (direct["via"], direct["reason"], direct["note"]) == (
        "direct",
        "other",
        "The declarant asked at the counter.",
    )
    assert (by_next["via"], by_next["reason"], by_next["note"]) == ("next", None, None)
    assert direct["controlling_decision_id"] == waiting["id"]


def test_a_declaration_with_no_control_is_opened_only_directly_and_marked_officer_initiated(
    client: TestClient,
) -> None:
    active_policy(client)
    active_taxonomy(client)
    active_settings(client)
    green = decide(client, declaration_id="D-9", line_items=GREEN)

    nothing = client.post("/v1/inspections/next", headers=OFFICER)
    inspection = opened(client, green["id"])

    assert (nothing.status_code, error(nothing)["code"]) == (404, "nothing_waiting")
    assert inspection["opening"] == {
        "via": "direct",
        "reason": "supervisor_instruction",
        "note": None,
        "officer_initiated": True,
    }
    assert inspection["decision"]["control_type"] == "none"


# --- office scoping of an inspection read by id ----------------------------------------


def test_an_inspection_of_another_office_is_not_found(
    client: TestClient, red_then_green: list[dict[str, Any]]
) -> None:
    inspection = opened(client, red_then_green[1]["id"])
    path = f"/v1/inspections/{inspection['id']}"

    responses = [
        client.get(path, headers=ELSEWHERE),
        client.get(f"{path}/events", headers=ELSEWHERE),
        client.post(
            f"{path}/take-over",
            json={"expected_sequence": 1, "reason": "Closer to it."},
            headers=ELSEWHERE,
        ),
    ]

    assert [(r.status_code, error(r)["code"]) for r in responses] == [(404, "not_found")] * 3
