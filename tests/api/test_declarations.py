"""Reading one declaration: its latest snapshot, its versions in the caller's view, what an
inspection of it follows, and where its inspection stands."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.factories import line
from tests.inspections_support import (
    ANYWHERE,
    ELSEWHERE,
    OFFICER,
    OTHER_OFFICER,
    act,
    decide,
    in_force,
    opened,
    uncontrolled,
)
from tests.reports_support import ready, signed
from tests.support import (
    AUDITOR,
    INTEGRATOR,
    bearer,
    data,
    enabled_plugin,
    error,
)

SHAPE = {
    "declaration_id",
    "office",
    "latest_version",
    "view",
    "declaration",
    "instruction",
    "versions",
    "inspection",
}
AMENDED_OUT = [line(1, hs_code="61091000", description="Cotton T-shirts")]
"""Chapter 61: out of the footwear rule that ``in_force`` puts in force."""


def _read(client: TestClient, declaration_id: str, headers: dict[str, str]) -> Any:
    response = client.get(f"/v1/declarations/{declaration_id}", headers=headers)
    assert response.status_code == 200, response.text
    return data(response)


def _status(client: TestClient, declaration_id: str = "D-1") -> dict[str, Any]:
    status: dict[str, Any] = _read(client, declaration_id, OFFICER)["inspection"]
    return status


@pytest.fixture
def rule(client: TestClient) -> dict[str, Any]:
    return in_force(client)


def test_an_officer_reads_the_latest_snapshot_and_every_version_newest_first(
    client: TestClient, rule: dict[str, Any]
) -> None:
    first = decide(client, declaration_id="D-1")
    second = decide(client, declaration_id="D-1", version=2, importer={"name": "Acme Ltd"})

    read = _read(client, "D-1", OFFICER)

    assert set(read) == SHAPE
    assert (read["declaration_id"], read["office"], read["latest_version"]) == ("D-1", "NBO", 2)
    assert read["view"] == "officer"
    assert read["declaration"]["importer"]["name"] == "Acme Ltd"
    assert [item["version"] for item in read["versions"]] == [2, 1]
    assert [item["decision"]["id"] for item in read["versions"]] == [second["id"], first["id"]]
    assert read["versions"][1]["decided_at"] == first["decided_at"]
    for item in read["versions"]:
        assert set(item) == {"version", "decided_at", "channel_rank", "decision"}
        assert "result" not in item["decision"]
        assert item["decision"]["reasons"][0]["rule_id"] == rule["rule_id"]


def test_each_version_comes_in_the_view_the_caller_may_see(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")

    officer, auditor, connector = (
        _read(client, "D-1", headers) for headers in (OFFICER, AUDITOR, INTEGRATOR)
    )

    assert [read["view"] for read in (officer, auditor, connector)] == [
        "officer",
        "full",
        "summary",
    ]
    assert set(officer["versions"][0]["decision"]) >= {"reasons", "services_unavailable"}
    assert set(auditor["versions"][0]["decision"]) >= {"result", "baseline_channel", "seed_id"}
    assert set(connector["versions"][0]["decision"]) == {
        "id",
        "declaration_id",
        "declaration_version",
        "channel",
        "control_type",
        "policy_version",
        "decided_at",
    }


def test_a_connector_is_told_neither_what_to_check_nor_the_inspection(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")

    read = _read(client, "D-1", INTEGRATOR)

    assert (read["instruction"], read["inspection"]) == (None, None)
    assert read["declaration"]["declaration_id"] == "D-1"


def test_the_channel_rank_is_the_channels_place_in_its_policy(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")
    uncontrolled(client, "D-2")

    controlled, green = (_read(client, one, OFFICER) for one in ("D-1", "D-2"))

    assert controlled["versions"][0]["channel_rank"] == {"rank": 1, "highest": 2}
    assert controlled["instruction"]["channel_rank"] == {"rank": 1, "highest": 2}
    assert green["instruction"]["channel_rank"] == {"rank": 0, "highest": 2}


def test_what_to_check_keeps_every_versions_reasons_and_says_the_control_stands(
    client: TestClient, rule: dict[str, Any]
) -> None:
    """Version 1 is sent to a documentary check by the rule; version 2 is amended out of it and
    held there (ADR 0015). The officer is told what an inspection would follow."""
    decide(client, declaration_id="D-1")
    held = decide(client, declaration_id="D-1", version=2, line_items=AMENDED_OUT)

    read = _read(client, "D-1", OFFICER)

    instruction = read["instruction"]
    assert (instruction["channel"], instruction["control_type"]) == ("orange", "documentary")
    assert instruction["id"] == held["id"]
    assert [reason["kind"] for reason in instruction["reasons"]] == ["rule", "standing"]
    assert instruction["reasons"][0]["rule_id"] == rule["rule_id"]
    assert instruction["reasons"][1] == {
        "kind": "standing",
        "since_version": 1,
        "key": "standing:1",
        "from_version": 2,
    }
    assert [reason["kind"] for reason in read["versions"][0]["decision"]["reasons"]] == ["standing"]


def test_each_reason_says_the_version_it_came_from_and_its_check(
    client: TestClient, rule: dict[str, Any]
) -> None:
    """Version 1 is controlled by the rule; version 2 changes the importer and still is. The
    rule's values are version 1's, which the officer must be able to tell from version 2's."""
    decide(client, declaration_id="D-1")
    decide(client, declaration_id="D-1", version=2, importer={"name": "Acme Ltd"})

    (reason, standing) = _read(client, "D-1", OFFICER)["instruction"]["reasons"]

    assert (reason["key"], reason["from_version"]) == (f"rule:{rule['rule_id']}@1", 1)
    assert (standing["key"], standing["from_version"]) == ("standing:1", 2)


def test_what_to_check_is_the_same_whoever_may_read_it(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")

    officer, auditor = (_read(client, "D-1", headers) for headers in (OFFICER, AUDITOR))

    assert officer["instruction"] == auditor["instruction"]


def test_a_declaration_of_another_office_is_not_found_for_an_officer_of_an_office(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")

    elsewhere = client.get("/v1/declarations/D-1", headers=ELSEWHERE)

    assert (elsewhere.status_code, error(elsewhere)["code"]) == (404, "not_found")
    assert _read(client, "D-1", ANYWHERE)["declaration_id"] == "D-1"


def test_an_unknown_declaration_is_not_found(client: TestClient, rule: dict[str, Any]) -> None:
    response = client.get("/v1/declarations/D-404", headers=OFFICER)

    assert (response.status_code, error(response)["code"]) == (404, "not_found")


def test_an_identifier_with_a_slash_reads(client: TestClient, rule: dict[str, Any]) -> None:
    decide(client, declaration_id="NBO/2026/17")

    encoded = client.get("/v1/declarations/NBO%2F2026%2F17", headers=OFFICER)

    assert data(encoded)["declaration_id"] == "NBO/2026/17"
    assert _read(client, "NBO/2026/17", OFFICER)["declaration_id"] == "NBO/2026/17"


def test_an_identifier_that_cannot_exist_is_refused(
    client: TestClient, rule: dict[str, Any]
) -> None:
    response = client.get("/v1/declarations/D 1", headers=OFFICER)

    assert (response.status_code, error(response)["code"]) == (422, "invalid_request")


def test_reading_needs_a_role_that_reads_decisions(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")

    anonymous = client.get("/v1/declarations/D-1")
    nobody = client.get("/v1/declarations/D-1", headers=bearer("someone", "unknown_role"))

    assert (anonymous.status_code, nobody.status_code) == (401, 403)


# --- Where the inspection stands --------------------------------------------------------------


def test_a_declaration_nothing_sends_to_control_has_no_inspection(
    client: TestClient, rule: dict[str, Any]
) -> None:
    uncontrolled(client, "D-1")

    assert _status(client) == {
        "status": "none",
        "waiting_since": None,
        "inspection_id": None,
        "owner": None,
        "report_id": None,
        "declaration_version": None,
    }


def test_a_controlled_declaration_waits_as_the_waiting_list_says(
    client: TestClient, rule: dict[str, Any]
) -> None:
    decide(client, declaration_id="D-1")
    waiting = client.get("/v1/inspections", params={"status": "waiting"}, headers=OFFICER)

    status = _status(client)

    (item,) = data(waiting)
    assert status["status"] == "waiting"
    assert status["waiting_since"] == item["waiting_since"]
    assert (status["inspection_id"], status["report_id"], status["declaration_version"]) == (
        None,
        None,
        None,
    )


def test_an_inspection_being_drafted_is_named_with_its_status_and_owner(
    client: TestClient, rule: dict[str, Any]
) -> None:
    inspection = opened(client, decide(client, declaration_id="D-1")["id"])

    drafted = _status(client)
    paused = data(act(client, inspection, "pause"))
    after_pause = _status(client)
    resumed = data(act(client, paused, "resume"))
    pending = act(
        client, resumed, "pending", reason="laboratory_analysis", expected_on="2030-01-01"
    )
    after_pending = _status(client)

    assert drafted == {
        "status": "open",
        "waiting_since": None,
        "inspection_id": inspection["id"],
        "owner": "officer-flo",
        "report_id": None,
        "declaration_version": 1,
    }
    assert pending.status_code == 200, pending.text
    assert (after_pause["status"], after_pending["status"]) == ("paused", "pending_external")


def test_a_signed_declaration_names_its_report_and_waits_again_for_a_newer_controlled_version(
    client: TestClient, rule: dict[str, Any]
) -> None:
    inspection = opened(client, decide(client, declaration_id="D-1")["id"])
    report = signed(client, ready(client, inspection))

    reported = _status(client)
    decide(client, declaration_id="D-1", version=2, importer={"name": "Acme Ltd"})
    again = _status(client)

    assert reported == {
        "status": "signed",
        "waiting_since": None,
        "inspection_id": None,
        "owner": None,
        "report_id": report["id"],
        "declaration_version": 1,
    }
    assert (again["status"], again["report_id"], again["declaration_version"]) == (
        "waiting",
        report["id"],
        1,
    )


def test_a_version_only_held_at_the_control_already_reported_does_not_wait_again(
    client: TestClient, rule: dict[str, Any]
) -> None:
    inspection = opened(client, decide(client, declaration_id="D-1")["id"])
    signed(client, ready(client, inspection))

    decide(client, declaration_id="D-1", version=2, line_items=AMENDED_OUT)

    assert _status(client)["status"] == "signed"


def test_the_owner_is_withheld_from_a_token_delegated_to_an_assistant(
    client: TestClient, rule: dict[str, Any]
) -> None:
    enabled_plugin(
        client, id="legal-assistant", kind="assistant", signals=[], base_url="http://legal.test"
    )
    opened(client, decide(client, declaration_id="D-1")["id"])
    issued = client.post("/v1/plugins/legal-assistant/token", headers=OTHER_OFFICER)
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}

    read = _read(client, "D-1", delegated)

    assert read["inspection"]["status"] == "open"
    assert read["inspection"]["owner"] is None
    assert read["view"] == "officer"
