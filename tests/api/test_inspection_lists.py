"""The waiting list, the lists of inspections, and "start next"."""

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
    active_settings,
    active_taxonomy,
    decide,
    in_force,
    opened,
    uncontrolled,
)
from tests.support import active_policy, data, error

ITEM_KEYS = {
    "decision_id",
    "declaration_id",
    "declaration_version",
    "office",
    "decided_at",
    "waiting_since",
    "channel",
    "control_type",
    "channel_rank",
    "inspection",
}


@pytest.fixture
def decisions(client: TestClient) -> dict[str, dict[str, Any]]:
    """Four decisions, oldest first: controlled at NBO, not controlled at NBO, controlled at
    MSA, controlled at NBO."""
    in_force(client)
    return {
        "first": decide(client, declaration_id="D-1"),
        "green": uncontrolled(client, "D-2"),
        "msa": decide(client, declaration_id="D-3", office="MSA"),
        "last": decide(client, declaration_id="D-4"),
    }


def _waiting(client: TestClient, headers: dict[str, str], **params: Any) -> list[str]:
    response = client.get(
        "/v1/inspections", params={"status": "waiting", **params}, headers=headers
    )
    assert response.status_code == 200, response.text
    return [item["declaration_id"] for item in data(response)]


def test_waiting_decisions_come_oldest_first_and_only_those_with_a_control(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    assert _waiting(client, ANYWHERE) == ["D-1", "D-3", "D-4"]
    assert _waiting(client, ANYWHERE, office="MSA") == ["D-3"]


def test_an_office_in_the_token_scopes_the_waiting_list(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    other_office = client.get(
        "/v1/inspections", params={"status": "waiting", "office": "MSA"}, headers=OFFICER
    )

    assert _waiting(client, OFFICER) == ["D-1", "D-4"]
    assert _waiting(client, OFFICER, office="NBO") == ["D-1", "D-4"]
    assert _waiting(client, ELSEWHERE) == ["D-3"]
    assert (other_office.status_code, error(other_office)["code"]) == (403, "outside_office")


def test_the_waiting_list_carries_no_reasons_and_no_count_of_them(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    response = client.get("/v1/inspections", headers=OFFICER)

    items = data(response)
    assert all(set(item) == ITEM_KEYS for item in items)
    assert "reason" not in response.text
    assert response.json()["meta"] == {"total": 2, "limit": 50, "offset": 0}
    assert (items[0]["channel"], items[0]["control_type"], items[0]["inspection"]) == (
        "orange",
        "documentary",
        None,
    )
    assert items[0]["channel_rank"] == {"rank": 1, "highest": 2}


def test_a_decision_leaves_the_waiting_list_once_inspected(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    inspection = opened(client, decisions["first"]["id"])

    open_list = data(client.get("/v1/inspections", params={"status": "open"}, headers=OFFICER))

    assert _waiting(client, OFFICER) == ["D-4"]
    assert [(item["declaration_id"], item["inspection"]["id"]) for item in open_list] == [
        ("D-1", inspection["id"])
    ]
    assert open_list[0]["inspection"]["owner"] == "officer-flo"
    assert data(client.get("/v1/inspections", params={"status": "paused"}, headers=OFFICER)) == []


def test_the_waiting_list_is_paged(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    page = client.get("/v1/inspections", params={"limit": 1, "offset": 1}, headers=ANYWHERE)

    assert [item["declaration_id"] for item in data(page)] == ["D-3"]
    assert page.json()["meta"] == {"total": 3, "limit": 1, "offset": 1}


@pytest.mark.parametrize(
    "policy",
    [
        {"random": {"default_rate": 1.0, "channel": "orange", "control_type": "none"}},
        {
            "channels": ["green", "orange"],
            "control_types": ["visual", "documentary"],
            "signal_thresholds": [],
            "random": {"default_rate": 1.0, "channel": "orange", "control_type": "visual"},
        },
    ],
    ids=["control-type-none", "default-control-type"],
)
def test_a_decision_whose_control_type_is_the_default_or_none_does_not_wait(
    client: TestClient, policy: dict[str, Any]
) -> None:
    active_policy(client, **policy)
    active_taxonomy(client)
    active_settings(client)
    decision = decide(client, line_items=[line(1, hs_code="01012100")])

    assert decision["channel"] == "orange"
    assert _waiting(client, ANYWHERE) == []


def test_start_next_opens_the_oldest_waiting_decision_at_the_officers_office(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    first = client.post("/v1/inspections/next", headers=OFFICER)
    second = client.post("/v1/inspections/next", headers=OTHER_OFFICER)
    none_left = client.post("/v1/inspections/next", headers=OFFICER)
    elsewhere = client.post("/v1/inspections/next", headers=ELSEWHERE)

    assert (first.status_code, second.status_code) == (201, 201)
    assert [data(first)["declaration_id"], data(second)["declaration_id"]] == ["D-1", "D-4"]
    assert (data(first)["owner"], data(second)["owner"]) == ("officer-flo", "officer-gus")
    assert (none_left.status_code, error(none_left)["code"]) == (404, "nothing_waiting")
    assert data(elsewhere)["declaration_id"] == "D-3"


def test_start_next_without_an_office_claim_takes_an_office_or_any(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    msa = client.post("/v1/inspections/next", params={"office": "MSA"}, headers=ANYWHERE)
    anywhere = client.post("/v1/inspections/next", headers=ANYWHERE)
    refused = client.post("/v1/inspections/next", params={"office": "MSA"}, headers=OFFICER)

    assert data(msa)["declaration_id"] == "D-3"
    assert data(anywhere)["declaration_id"] == "D-1"
    assert (refused.status_code, error(refused)["code"]) == (403, "outside_office")


def test_an_unknown_list_status_is_refused(client: TestClient) -> None:
    response = client.get("/v1/inspections", params={"status": "signed"}, headers=OFFICER)

    assert response.status_code == 422


def test_an_officer_lists_their_own_inspections_being_drafted(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    mine = opened(client, decisions["first"]["id"])
    opened(client, decisions["last"]["id"], OTHER_OFFICER)

    response = client.get(
        "/v1/inspections", params={"status": "open", "mine": True}, headers=OFFICER
    )
    everyone = data(client.get("/v1/inspections", params={"status": "open"}, headers=OFFICER))

    assert [item["inspection"]["id"] for item in data(response)] == [mine["id"]]
    assert response.json()["meta"]["total"] == 1
    assert len(everyone) == 2


def test_nothing_waiting_has_an_owner_to_list_by(
    client: TestClient, decisions: dict[str, dict[str, Any]]
) -> None:
    response = client.get(
        "/v1/inspections", params={"status": "waiting", "mine": True}, headers=OFFICER
    )

    assert (response.status_code, error(response)["code"]) == (422, "invalid_request")
