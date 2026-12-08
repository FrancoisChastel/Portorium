"""Statistics on small, chosen cases: what counts as non-response, amendments, the minimum,
thresholds, the method for a rule of the default channel, and the random-check monitor's office
threshold."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from portorium.db import utcnow
from portorium.decisions.sampler import uniform_draw
from tests.conftest import FakePluginHosts
from tests.factories import SEED, declaration_payload, line
from tests.inspections_support import decide, in_force
from tests.statistics_support import ANALYST, cell, inspect, performance
from tests.support import (
    INTEGRATOR,
    active_policy,
    active_rule,
    bearer_at,
    data,
    enabled_plugin,
)

EXPORTS_DRAWN = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow"],
    "rates": {"NBO:export": 1.0},
    "channel": "orange",
    "control_type": "documentary",
}
"""Every export is a random check, no import is."""
ELECTRONICS = [line(1, hs_code="85171300")]


def _decide(client: TestClient, declaration_id: str, **overrides: Any) -> dict[str, Any]:
    payload = declaration_payload(declaration_id=declaration_id, **overrides)
    response = client.post("/v1/decisions", json=payload, headers=INTEGRATOR)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = data(response)
    return result


def _get(client: TestClient, route: str, **params: str) -> Any:
    response = client.get(route, params=params, headers=ANALYST)
    assert response.status_code == 200, response.text
    return data(response)


def test_never_inspected_not_performed_and_inspected_too_early_are_non_response(
    client: TestClient,
) -> None:
    rule = in_force(client, random=EXPORTS_DRAWN)
    early = _decide(client, "D-EARLY", flow="import")
    inspect(client, early["id"])
    _decide(client, "D-EARLY", flow="export", version=2)
    _decide(client, "D-NEVER", flow="export")
    inspect(client, _decide(client, "D-NOT-DONE", flow="export")["id"], performed=False)
    inspect(client, _decide(client, "D-DONE", flow="export")["id"])

    measured = performance(client, rule)

    members, census = measured["control_group_response"], measured["census_response"]
    assert (members["events"], members["n"]) == (1, 4)
    assert (census["events"], census["n"]) == (2, 4)
    summary = _get(client, "/v1/performance/control-group")
    assert [(item["segment"], item["members"]) for item in summary["segments"]] == [
        ("NBO:export", 4)
    ]


def _drawn_between(low: float, high: float) -> str:
    """A declaration id whose draw, under the test seed, is in ``[low, high)``."""
    for number in range(1000):
        candidate = f"D-AMEND-{number}"
        if low <= uniform_draw(SEED, candidate) < high:
            return candidate
    raise AssertionError("no declaration id draws there")


def test_an_amendment_into_a_lower_rate_segment_stays_in_the_group_at_its_first_weight(
    client: TestClient,
) -> None:
    rates = {"NBO:import": 0.5, "NBO:export": 0.1}
    in_force(client, random=EXPORTS_DRAWN | {"rates": rates})
    declaration_id = _drawn_between(0.1, 0.5)
    first = _decide(client, declaration_id, flow="import", line_items=ELECTRONICS)
    amended = _decide(client, declaration_id, flow="export", line_items=ELECTRONICS, version=2)

    summary = _get(client, "/v1/performance/control-group")
    listed = _get(client, "/v1/performance/amendments")["amendments"]

    assert (first["channel"], amended["channel"]) == ("orange", "green")
    assert [(item["segment"], item["rates"], item["members"]) for item in summary["segments"]] == [
        ("NBO:import", [0.5], 1)
    ]
    assert [
        (item["declaration_id"], item["earlier"]["selected"], item["later"]["selected"])
        for item in listed
    ] == [(declaration_id, True, False)]
    assert (listed[0]["earlier"]["segment"], listed[0]["later"]["segment"]) == (
        "NBO:import",
        "NBO:export",
    )


def test_below_the_minimum_every_figure_says_what_is_missing(client: TestClient) -> None:
    rule = in_force(client)
    inspect(client, decide(client)["id"], irregular=True)

    figures = cell(performance(client, rule))["all"]

    assert figures["precision"] == {
        "status": "not_enough_inspections",
        "method": "wilson",
        "value": None,
        "lower": None,
        "upper": None,
        "counts": [],
        "missing": [{"cell": "flagged", "irregularities": 9, "inspections": 29}],
    }
    assert figures["base_rate"]["missing"] == [
        {"cell": "control_group", "irregularities": 10, "inspections": 30}
    ]
    assert [item["cell"] for item in figures["lift"]["missing"]] == ["flagged", "control_group"]


def test_a_rule_of_the_default_channel_is_measured_on_the_control_group(
    client: TestClient,
) -> None:
    in_force(client)
    green = active_rule(client, channel="green", control_type="documentary", title="Green check")
    decide(client)

    measured = performance(client, green)

    assert measured["method"] == "control_group"
    assert measured["census_response"] is None
    assert measured["flagged"] == 1


def _scores(by_declaration: dict[str, float]) -> Any:
    def answer(request: httpx.Request) -> httpx.Response:
        declaration_id = request.read().decode().split('"declaration_id":"', 1)[1].split('"', 1)[0]
        signals = [{"name": "p_fraud", "score": by_declaration[declaration_id]}]
        return httpx.Response(200, json={"model_version": "xgb-7", "signals": signals})

    return answer


def test_each_threshold_of_a_policy_is_measured_on_what_its_score_met(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    active_policy(client)
    enabled_plugin(client)
    plugin_hosts.handlers["ml-scorer.test"] = _scores({"D-1": 0.83, "D-2": 0.5, "D-3": 0.1})
    for declaration_id in ("D-1", "D-2", "D-3"):
        _decide(client, declaration_id)

    body = _get(client, "/v1/performance/thresholds", signal="ml-scorer.p_fraud")

    shown = [
        (
            item["at_least"],
            item["channel"],
            item["method"],
            item["flagged"],
            item["selectivity"]["counts"][0]["events"],
            item["selectivity"]["counts"][0]["n"],
        )
        for item in body["thresholds"]
    ]
    assert shown == [
        (0.4, "orange", "hybrid", 2, 2, 3),
        (0.7, "red", "hybrid", 1, 1, 3),
    ]
    assert _get(client, "/v1/performance/thresholds", signal="other.signal")["thresholds"] == []


def test_figures_as_of_a_past_time_leave_out_what_came_after(client: TestClient) -> None:
    rule = in_force(client)
    inspect(client, decide(client, declaration_id="D-1")["id"])
    between = utcnow()
    inspect(client, decide(client, declaration_id="D-2")["id"])

    then = performance(client, rule, as_of=between.isoformat())
    now = performance(client, rule)
    before = _get(client, "/v1/performance/rules", as_of=(between - timedelta(days=1)).isoformat())

    assert (then["flagged"], now["flagged"]) == (1, 2)
    assert before["rules"] == []


def _report_at(client: TestClient, office: str, officer: str, number: int) -> None:
    decision = _decide(client, f"D-{office}-{number}", office=office)
    inspect(client, decision["id"], headers=bearer_at(office, officer, "verifier"))


def test_an_office_with_fewer_than_five_officers_is_folded_into_the_network(
    client: TestClient,
) -> None:
    in_force(client)
    for number in range(5):
        _report_at(client, "NBO", f"officer-{number}", number)
    for number in range(3):
        _report_at(client, "MSA", f"officer-msa-{number % 2}", number)

    body = _get(client, "/v1/performance/random-quality")

    assert [(item["office"], item["officers"]) for item in body["offices"]] == [("NBO", 5)]
    assert body["folded_offices"] == ["MSA"]
    assert body["network"]["targeted_inspections"] == 8
    assert body["min_officers"] == 5
    assert body["network"]["direct_openings"]["status"] == "not_enough_inspections"
    assert "officer" not in str(body["network"]).replace("officers", "")


@pytest.mark.parametrize(("since_hours", "counted"), [(-1, 1), (1, 0)])
def test_random_quality_counts_first_reports_signed_since(
    client: TestClient, since_hours: int, counted: int
) -> None:
    in_force(client)
    _report_at(client, "NBO", "officer-1", 1)
    now = utcnow()

    body = _get(
        client,
        "/v1/performance/random-quality",
        since=(now + timedelta(hours=since_hours)).isoformat(),
        as_of=(now + timedelta(hours=2)).isoformat(),
    )

    assert body["network"]["targeted_inspections"] == counted
