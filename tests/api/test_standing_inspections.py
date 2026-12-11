"""Inspections under a standing control (ADR 0015).

The signed report discharges the control: a later version held at it asks for no new inspection,
and only a version whose own content or draw calls for a control brings the declaration back. An
inspection follows the latest version, which carries the control, with the reasons of every
version; the standing is shown, never checked.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.factories import comparison, line
from tests.inspections_support import (
    OFFICER,
    OPENING,
    OTHER_OFFICER,
    decide,
    in_force,
    opened,
)
from tests.reports_support import ready, signed
from tests.support import active_rule, data, error

LIVE_ANIMALS = [line(1, hs_code="01012100")]
KNITWEAR = [line(1, hs_code="61091000")]


def _waiting(client: TestClient) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = data(client.get("/v1/inspections", headers=OFFICER))
    return found


@pytest.fixture
def reported(client: TestClient) -> dict[str, Any]:
    """D-1 version 1, sent to orange/documentary by the footwear rule, inspected and signed."""
    in_force(client)
    first = decide(client, declaration_id="D-1")
    return signed(client, ready(client, opened(client, first["id"])))


def test_after_a_report_an_amendment_held_at_its_control_does_not_wait(
    client: TestClient, reported: dict[str, Any]
) -> None:
    held = decide(client, declaration_id="D-1", version=2, line_items=LIVE_ANIMALS)

    refused = client.post(
        f"/v1/decisions/{held['id']}/inspection", json=OPENING, headers=OTHER_OFFICER
    )

    assert (held["channel"], held["control_type"]) == ("orange", "documentary")
    assert _waiting(client) == []
    assert error(client.post("/v1/inspections/next", headers=OTHER_OFFICER))["code"] == (
        "nothing_waiting"
    )
    assert (refused.status_code, error(refused)["code"]) == (409, "report_exists")
    assert error(refused)["details"] == {"report_id": reported["id"]}


def test_after_a_report_an_amendment_whose_own_content_is_controlled_waits_again(
    client: TestClient, reported: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1", version=2, line_items=LIVE_ANIMALS)
    again = decide(client, declaration_id="D-1", version=3)

    (item,) = _waiting(client)
    draft = data(client.post("/v1/inspections/next", headers=OTHER_OFFICER))

    assert (item["declaration_version"], item["waiting_since"]) == (3, again["decided_at"])
    assert (draft["revision"], draft["declaration_version"]) == (2, 3)
    assert draft["opening"]["via"] == "newer_controlled_version"
    assert draft["revises"]["report_id"] == reported["id"]


def test_an_inspection_keeps_the_reasons_of_every_version_and_shows_the_standing_unchecked(
    client: TestClient,
) -> None:
    footwear = in_force(client)
    knitwear = active_rule(
        client,
        title="Knitwear, chapter 61",
        expression=comparison("hs.chapter", "equals", "61"),
        channel="orange",
        control_type="scanner",
    )
    decide(client, declaration_id="D-1")
    latest = decide(client, declaration_id="D-1", version=2, line_items=KNITWEAR)

    inspection = data(client.post("/v1/inspections/next", headers=OFFICER))

    assert inspection["controlling_decision_id"] == latest["id"]
    assert (inspection["decision"]["channel"], inspection["decision"]["control_type"]) == (
        "orange",
        "scanner",
    )
    reasons = inspection["decision"]["reasons"]
    assert [reason.get("rule_id") for reason in reasons] == [
        footwear["rule_id"],
        knitwear["rule_id"],
        None,
    ]
    assert reasons[-1] == {
        "kind": "standing",
        "since_version": 1,
        "key": "standing:1",
        "from_version": 2,
    }
    assert [reason["from_version"] for reason in reasons] == [1, 2, 2]
    assert inspection["decision"]["channel_rank"] == {"rank": 1, "highest": 2}
    assert [check["reason"] for check in inspection["draft"]["reason_checks"]] == [
        f"rule:{footwear['rule_id']}@1",
        f"rule:{knitwear['rule_id']}@1",
    ]
    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))
    assert read["decision"]["reasons"] == reasons


def test_a_version_decided_after_the_opening_adds_no_reason_to_the_inspection(
    client: TestClient,
) -> None:
    in_force(client)
    active_rule(
        client,
        title="Knitwear, chapter 61",
        expression=comparison("hs.chapter", "equals", "61"),
        channel="orange",
        control_type="scanner",
    )
    decide(client, declaration_id="D-1")
    inspection = data(client.post("/v1/inspections/next", headers=OFFICER))

    decide(client, declaration_id="D-1", version=2, line_items=KNITWEAR)
    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))

    assert [reason["kind"] for reason in read["decision"]["reasons"]] == ["rule"]
    assert read["decision"]["reasons"] == inspection["decision"]["reasons"]
