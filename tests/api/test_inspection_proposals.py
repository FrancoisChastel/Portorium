"""Automatic findings, from a signal provider's answer to the officer's confirmation."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakePluginHosts
from tests.inspections_support import OFFICER, OPENING, decide, in_force, opened, send
from tests.support import ADMIN, data, enabled_plugin, error

PROPOSALS = [
    {
        "type": "VAL.001",
        "line_no": 1,
        "prefill": {"declared_value": "10000", "found_value": 15000},
        "confidence": 0.7,
        "rationale": "Value per kilogram far below the reference.",
    },
    {"type": "XYZ.123", "prefill": {"anything": "at all"}},
    {"type": "QTY.003", "line_no": 2, "prefill": {"colour": "red", "quantity": "40"}},
]


@pytest.fixture
def proposed(client: TestClient, plugin_hosts: FakePluginHosts) -> dict[str, Any]:
    """A decision whose signal provider proposed three findings, and its inspection."""
    in_force(client)
    enabled_plugin(client)
    answer = {
        "model_version": "xgb-7",
        "signals": [{"name": "p_fraud", "score": 0.1}],
        "proposed_findings": PROPOSALS,
    }
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    decision = decide(client)
    result: dict[str, Any] = opened(client, decision["id"])
    return result


def test_proposals_are_copied_into_the_inspection_and_what_does_not_fit_is_recorded(
    proposed: dict[str, Any],
) -> None:
    draft = proposed["draft"]

    assert [
        (p["id"], p["type"], p["line_no"], p["prefill"], p["status"]) for p in draft["proposals"]
    ] == [
        ("P1", "VAL.001", 1, {"declared_value": "10000", "found_value": "15000"}, "proposed"),
        ("P2", "QTY.003", 2, {"quantity": "40"}, "proposed"),
    ]
    assert (draft["proposals"][0]["plugin_id"], draft["proposals"][0]["model_version"]) == (
        "ml-scorer",
        "xgb-7",
    )
    assert [(d["index"], d["type"], d["field"], d["reason"]) for d in draft["dropped"]] == [
        (1, "XYZ.123", None, "unknown_type"),
        (2, "QTY.003", "colour", "undeclared_field"),
    ]
    assert [p["about"] for p in proposed["blockers"] if p["code"] == "proposal_undecided"] == [
        ["P1"],
        ["P2"],
    ]


def test_confirming_creates_a_pre_filled_finding_that_names_its_plugin(
    client: TestClient, proposed: dict[str, Any]
) -> None:
    response = send(
        client,
        proposed,
        {"kind": "proposal_confirmed", "proposal_id": "P1", "fields": {"comment": "Agreed."}},
    )

    after = data(response)
    (finding,) = after["draft"]["findings"]
    assert finding["provenance"] == {
        "source": "automatic",
        "proposal_id": "P1",
        "plugin_id": "ml-scorer",
        "plugin_version": "1.2.0",
        "model_version": "xgb-7",
    }
    assert (finding["decision"], finding["locked"]) == (
        "confirmed",
        ["line_no", "declared_value", "found_value"],
    )
    assert after["draft"]["proposals"][0]["status"] == "confirmed"


def test_rejecting_needs_a_reason_and_records_it(
    client: TestClient, proposed: dict[str, Any]
) -> None:
    silent = send(client, proposed, {"kind": "proposal_rejected", "proposal_id": "P2"})
    rejected = send(
        client,
        proposed,
        {"kind": "proposal_rejected", "proposal_id": "P2", "reason": "Counted 40, as declared."},
    )

    assert silent.status_code == 422
    proposal = data(rejected)["draft"]["proposals"][1]
    assert (proposal["status"], proposal["rejection"]) == ("rejected", "Counted 40, as declared.")


def test_once_every_proposal_is_decided_none_blocks(
    client: TestClient, proposed: dict[str, Any]
) -> None:
    current = data(send(client, proposed, {"kind": "proposal_confirmed", "proposal_id": "P1"}))
    current = data(
        send(
            client,
            current,
            {"kind": "proposal_rejected", "proposal_id": "P2", "reason": "Not found on site."},
        )
    )

    assert "proposal_undecided" not in {problem["code"] for problem in current["problems"]}


def test_a_proposal_is_decided_once(client: TestClient, proposed: dict[str, Any]) -> None:
    current = data(send(client, proposed, {"kind": "proposal_confirmed", "proposal_id": "P1"}))

    again = send(client, current, {"kind": "proposal_confirmed", "proposal_id": "P1"})

    assert (again.status_code, error(again)["code"]) == (422, "invalid_request")


def test_the_decision_with_proposals_still_verifies(
    client: TestClient, proposed: dict[str, Any]
) -> None:
    verified = client.post(f"/v1/decisions/{proposed['decision_id']}/verify", headers=ADMIN)

    assert data(verified) == {"status": "reproduced", "differences": []}
    officer = client.get(f"/v1/decisions/{proposed['decision_id']}", headers=OFFICER)
    assert "proposed_findings" not in officer.text


@pytest.mark.parametrize("value", ["1E+999999999", "1E+3000000", "-1E+20"])
def test_a_pre_filled_number_out_of_bounds_is_dropped_and_the_inspection_opens(
    client: TestClient, plugin_hosts: FakePluginHosts, value: str
) -> None:
    in_force(client)
    enabled_plugin(client)
    proposal = {"type": "VAL.001", "line_no": 1, "prefill": {"found_value": value}}
    answer = {
        "model_version": "xgb-7",
        "signals": [{"name": "p_fraud", "score": 0.1}],
        "proposed_findings": [proposal],
    }
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)

    response = client.post(
        f"/v1/decisions/{decide(client)['id']}/inspection", json=OPENING, headers=OFFICER
    )

    assert response.status_code == 201, response.text
    assert len(response.content) < 20_000
    draft = data(response)["draft"]
    assert draft["proposals"][0]["prefill"] == {}
    assert [(d["field"], d["reason"]) for d in draft["dropped"]] == [
        ("found_value", "invalid_value")
    ]
