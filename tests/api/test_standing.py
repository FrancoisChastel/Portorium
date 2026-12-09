"""A control, once ordered, stands (ADR 0015).

A version of a declaration is decided on its own content, then held at what its lower versions
were given: an amendment never lowers the channel or the control type. Versions are decided in
order, and verification derives the standing again from the lower versions.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from portorium.decisions.orm import Decision
from portorium.decisions.service import ENGINE_VERSION
from portorium.index import rows
from portorium.index.orm import DecisionFact, DecisionRuleHit
from portorium.plugins.client import fetch_signals
from tests.conftest import FakePluginHosts
from tests.factories import declaration_payload, line
from tests.support import (
    AUDITOR,
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    data,
    enabled_plugin,
    error,
    tampering,
)

AMENDED_OUT = [line(hs_code="61091000", description="Cotton T-shirts")]
"""Chapter 61: out of the footwear rule, and out of the footwear segment."""
FOOTWEAR_DRAWN = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow", "hs_chapter"],
    "rates": {"NBO:import:64": 1.0},
    "channel": "orange",
    "control_type": "documentary",
}


def decide(client: TestClient, version: int = 1, **overrides: Any) -> httpx.Response:
    payload = declaration_payload(version=version, **overrides)
    response: httpx.Response = client.post(
        "/v1/decisions", json=payload, headers=INSPECTING_CONNECTOR
    )
    return response


def decided(client: TestClient, version: int = 1, **overrides: Any) -> dict[str, Any]:
    response = decide(client, version, **overrides)
    assert response.status_code == 201, response.text
    decision: dict[str, Any] = data(response)
    return decision


def outcome(decision: dict[str, Any]) -> tuple[str, str]:
    return decision["channel"], decision["control_type"]


def verify(client: TestClient, decision_id: str) -> dict[str, Any]:
    response = client.post(f"/v1/decisions/{decision_id}/verify", headers=AUDITOR)
    assert response.status_code == 200, response.text
    verification: dict[str, Any] = data(response)
    return verification


def fields(verification: dict[str, Any]) -> set[str]:
    return {difference["field"] for difference in verification["differences"]}


def test_amendment_out_of_a_rule_stays_at_the_rules_control(client: TestClient) -> None:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    first = decided(client)

    amended = decided(client, version=2, line_items=AMENDED_OUT)

    assert outcome(first) == ("red", "physical")
    assert outcome(amended) == ("red", "physical")
    assert amended["result"]["unheld"] == {"channel": "green", "control_type": "none"}
    assert amended["result"]["standing"] == {
        "since_version": 1,
        "channel": "red",
        "control_type": "physical",
        "warnings": [],
    }
    assert amended["result"]["rule_hits"] == []
    assert amended["result"]["basis"]["layer"] == "default"
    assert (amended["baseline_channel"], amended["baseline_control_type"]) == ("green", "none")
    assert "standing" not in first["result"]
    assert "unheld" not in first["result"]
    assert amended["engine_version"] == ENGINE_VERSION == "0.2.0.dev0"


def test_amendment_into_a_segment_with_a_lower_rate_stays_controlled(client: TestClient) -> None:
    active_policy(client, random=FOOTWEAR_DRAWN)
    first = decided(client)

    amended = decided(client, version=2, line_items=AMENDED_OUT)

    assert (first["result"]["random"]["selected"], outcome(first)) == (
        True,
        ("orange", "documentary"),
    )
    assert amended["result"]["random"]["selected"] is False
    assert amended["result"]["random"]["draw"] == first["result"]["random"]["draw"]
    assert outcome(amended) == ("orange", "documentary")
    assert amended["result"]["unheld"] == {"channel": "green", "control_type": "none"}


def test_physical_control_never_becomes_documentary(client: TestClient) -> None:
    active_policy(client)
    active_rule(client, channel="orange", control_type="physical")
    active_rule(
        client,
        expression={"type": "comparison", "field": "hs.chapter", "op": "equals", "value": "61"},
        channel="orange",
        control_type="documentary",
    )
    decided(client)

    amended = decided(client, version=2, line_items=AMENDED_OUT)

    assert amended["result"]["unheld"] == {"channel": "orange", "control_type": "documentary"}
    assert outcome(amended) == ("orange", "physical")


def test_every_lower_version_counts_not_only_the_one_before(client: TestClient) -> None:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    decided(client)
    decided(client, version=2, line_items=AMENDED_OUT)

    third = decided(client, version=3, line_items=AMENDED_OUT, fob_value="8000")

    assert outcome(third) == ("red", "physical")
    assert third["result"]["standing"]["since_version"] == 1


def test_a_declaration_never_controlled_has_no_standing(client: TestClient) -> None:
    active_policy(client)
    decided(client)

    amended = decided(client, version=2, line_items=AMENDED_OUT)

    assert outcome(amended) == ("green", "none")
    assert {"standing", "unheld"}.isdisjoint(amended["result"])


def test_a_policy_that_drops_a_code_holds_at_its_strictest(client: TestClient) -> None:
    active_policy(
        client,
        channels=["green", "amber", "red"],
        signal_thresholds=[],
        random={"default_rate": 1.0, "channel": "amber", "control_type": "documentary"},
    )
    first = decided(client)
    active_policy(client)

    amended = decided(client, version=2)

    assert outcome(first) == ("amber", "documentary")
    assert outcome(amended) == ("red", "documentary")
    assert amended["result"]["standing"]["warnings"] == [
        "Version 1 was given the channel 'amber', which the policy does not define: "
        "the standing takes its strictest channel, 'red'."
    ]
    assert verify(client, amended["id"]) == {"status": "reproduced", "differences": []}


# --- versions in order ------------------------------------------------------------------------


def test_a_version_lower_than_one_decided_is_refused(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": 0.1}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    first, third = decided(client), decided(client, version=3)
    calls = len(plugin_hosts.requests)

    refused = decide(client, version=2)

    assert (refused.status_code, error(refused)["code"]) == (409, "version_out_of_order")
    assert error(refused)["details"] == {"highest_version": 3}
    assert len(plugin_hosts.requests) == calls
    assert [data(decide(client, version=v))["id"] for v in (1, 3)] == [first["id"], third["id"]]


def test_a_higher_version_decided_while_plugins_answered_is_refused_under_the_lock(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    active_policy(client)
    first = decided(client)

    def a_higher_version_is_decided_meanwhile(*args: Any) -> Any:
        stored = db.get(Decision, first["id"])
        assert stored is not None
        columns = {column.name: getattr(stored, column.name) for column in Decision.__table__.c}
        db.add(Decision(**(columns | {"id": "higher", "declaration_version": 3})))
        db.commit()
        return fetch_signals(*args)

    monkeypatch.setattr(
        "portorium.decisions.service.fetch_signals", a_higher_version_is_decided_meanwhile
    )

    refused = decide(client, version=2)

    assert (refused.status_code, error(refused)["code"]) == (409, "version_out_of_order")
    versions = db.execute(select(Decision.declaration_version)).scalars()
    assert sorted(versions) == [1, 3]


# --- verification -----------------------------------------------------------------------------


@pytest.fixture
def amended(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    return decided(client), decided(client, version=2, line_items=AMENDED_OUT)


def test_a_held_decision_is_reproduced(
    client: TestClient, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    for decision in amended:
        assert verify(client, decision["id"]) == {"status": "reproduced", "differences": []}


def test_a_standing_changed_in_the_stored_result_is_a_standing_difference(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    _, second = amended
    with tampering(db):
        stored = db.get(Decision, second["id"])
        assert stored is not None
        standing = stored.result["standing"] | {"since_version": 7, "channel": "orange"}
        stored.result = stored.result | {"standing": standing}

    verification = verify(client, second["id"])

    assert verification["status"] == "mismatch"
    assert {"standing.since_version", "standing.channel"} <= fields(verification)
    assert {
        "field": "standing.channel",
        "stored": "orange",
        "recomputed": "red",
    } in verification["differences"]


def test_a_lower_version_changed_afterwards_is_a_standing_difference_of_the_higher(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    first, second = amended
    with tampering(db):
        stored = db.get(Decision, first["id"])
        assert stored is not None
        stored.channel, stored.control_type = "orange", "documentary"

    verification = verify(client, second["id"])

    assert verification["status"] == "mismatch"
    assert fields(verification) == {"standing.channel", "standing.control_type"}


def test_a_standing_whose_lower_versions_cannot_be_read_is_reported(
    client: TestClient, db: Session, amended: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    first, second = amended
    with tampering(db):
        stored = db.get(Decision, first["id"])
        assert stored is not None
        stored.channel = "Not a code"

    verification = verify(client, second["id"])

    assert "standing.inputs" in fields(verification)


# --- the decision index (index version 2) ----------------------------------------------------


def _amended_out_of_the_rule(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    active_policy(client)
    active_rule(client)
    return decided(client), decided(client, version=2, line_items=AMENDED_OUT)


def test_a_held_decision_is_indexed_with_the_version_its_control_stands_since(
    client: TestClient, db: Session
) -> None:
    first, held = _amended_out_of_the_rule(client)

    facts = [db.get(DecisionFact, decision["id"]) for decision in (first, held)]

    assert [(fact.index_version, fact.standing_since_version) for fact in facts if fact] == [
        (2, None),
        (2, 1),
    ]
    assert facts[1] is not None
    assert (facts[1].channel, facts[1].baseline_channel) == ("orange", "green")
    assert (
        db.execute(select(DecisionRuleHit).where(DecisionRuleHit.decision_id == held["id"])).all()
        == []
    )
    for decision in (first, held):
        assert verify(client, decision["id"]) == {"status": "reproduced", "differences": []}


def test_a_fact_written_under_index_version_1_keeps_verifying(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Facts indexed before 0008 (and by migration 0004's frozen copy) are version 1, which
    records no standing."""
    monkeypatch.setattr(rows, "INDEX_VERSION", 1)
    first, held = _amended_out_of_the_rule(client)
    monkeypatch.undo()

    fact = db.get(DecisionFact, held["id"])

    assert fact is not None
    assert (fact.index_version, fact.standing_since_version) == (1, None)
    for decision in (first, held):
        assert verify(client, decision["id"]) == {"status": "reproduced", "differences": []}


def test_a_standing_changed_in_the_index_is_a_mismatch_on_the_index(
    client: TestClient, db: Session
) -> None:
    _, held = _amended_out_of_the_rule(client)
    with tampering(db):
        db.execute(
            update(DecisionFact)
            .where(DecisionFact.decision_id == held["id"])
            .values(standing_since_version=None)
        )

    verification = verify(client, held["id"])

    assert verification["status"] == "mismatch"
    assert fields(verification) == {"index.decision_facts"}
