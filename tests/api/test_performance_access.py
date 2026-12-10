"""Who reads statistics, and what a request can and cannot change.

Statistics are for analysts: every route needs ``rules:read`` and refuses officers and the tokens
they delegate (ADR 0013). An account that holds the officer role with any role that reads rules,
policies or the audit log is refused before it reaches a route (ADR 0014). The weighting, the
confidence level and the minimum are deployment settings: no request parameter changes them.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.statistics.power import half_width, required_inspections
from tests.inspections_support import decide, in_force
from tests.reports_support import delegated_by
from tests.statistics_support import ANALYST, inspect
from tests.support import AUDITOR, INTEGRATOR, VERIFIER, bearer, data, error

POWER = "/v1/performance/control-group/power"
ROUTES = [
    "/v1/performance/rules",
    "/v1/performance/thresholds",
    "/v1/performance/control-group",
    POWER,
    "/v1/performance/random-quality",
    "/v1/performance/amendments",
]
QUALITY = "/v1/performance/random-quality"
ASKED = {POWER: {"base_rate": "0.05", "half_width": "0.01"}, QUALITY: {"month": "2026-01"}}
"""What a route needs asked."""
OVERRIDES = {
    "min_irregularities": "1",
    "min_inspections": "1",
    "minimum": "0",
    "confidence": "0.5",
    "weighting": "unweighted",
    "method": "control_group",
}


@pytest.fixture
def rule(client: TestClient) -> dict[str, Any]:
    """A rule with one inspected declaration."""
    found = in_force(client)
    inspect(client, decide(client)["id"], irregular=True)
    return found


def _rule_route(rule: dict[str, Any]) -> str:
    return f"/v1/rules/{rule['rule_id']}/versions/{rule['version']}/performance"


@pytest.mark.parametrize("route", ROUTES)
def test_officers_are_refused_whatever_else_they_hold(
    client: TestClient, rule: dict[str, Any], route: str
) -> None:
    officer_and_analyst = bearer("officer-flo", "verifier", "auditor")
    delegated = delegated_by(client, VERIFIER)
    asked = ASKED.get(route, {})
    forbidden = [
        client.get(route, params=asked, headers=headers)
        for headers in (VERIFIER, delegated, INTEGRATOR)
    ]
    combined = client.get(route, params=asked, headers=officer_and_analyst)

    assert [(r.status_code, error(r)["code"]) for r in forbidden] == [(403, "forbidden")] * 3
    assert (combined.status_code, error(combined)["code"]) == (403, "role_conflict")
    assert client.get(route, params=asked, headers=AUDITOR).status_code == 200


def test_the_rule_version_route_is_refused_to_officers_too(
    client: TestClient, rule: dict[str, Any]
) -> None:
    officer_and_author = bearer("officer-flo", "verifier", "rule_author")

    officer = client.get(_rule_route(rule), headers=VERIFIER)
    combined = client.get(_rule_route(rule), headers=officer_and_author)

    assert (officer.status_code, error(officer)["code"]) == (403, "forbidden")
    assert (combined.status_code, error(combined)["code"]) == (403, "role_conflict")
    assert client.get(_rule_route(rule), headers=ANALYST).status_code == 200


def test_an_analysts_delegated_token_reads_statistics(
    client: TestClient, rule: dict[str, Any]
) -> None:
    response = client.get("/v1/performance/rules", headers=delegated_by(client, ANALYST))

    assert response.status_code == 200


@pytest.mark.parametrize("route", ROUTES)
def test_no_parameter_changes_the_method_the_confidence_or_the_minimum(
    client: TestClient, rule: dict[str, Any], route: str
) -> None:
    asked = ASKED.get(route, {}) | {"as_of": "2030-01-01T00:00:00+00:00"}
    plain = client.get(route, params=asked, headers=ANALYST)

    shopped = client.get(route, params=asked | OVERRIDES, headers=ANALYST)

    assert data(shopped) == data(plain)
    assert data(plain)["settings"] == {
        "weighting": "inverse_rate",
        "confidence": 0.95,
        "min_irregularities": 10,
        "min_inspections": 30,
    }


def test_no_route_declares_a_parameter_for_the_method_the_confidence_or_the_minimum(
    client: TestClient,
) -> None:
    paths = client.get("/openapi.json").json()["paths"]

    declared = {
        parameter["name"]
        for path, operations in paths.items()
        if "performance" in path
        for operation in operations.values()
        for parameter in operation.get("parameters", [])
    }

    assert declared == {
        "as_of",
        "month",
        "rule_id",
        "version",
        "signal",
        "segment",
        "limit",
        "offset",
        "base_rate",
        "half_width",
        "inspections",
    }


def test_every_response_states_its_as_of_confidence_and_settings(
    client: TestClient, rule: dict[str, Any]
) -> None:
    as_of = "2030-01-01T00:00:00Z"

    bodies = [
        data(client.get(route, params=ASKED.get(route, {}) | {"as_of": as_of}, headers=ANALYST))
        for route in ROUTES
    ]

    for body in bodies:
        assert body["confidence"] == 0.95
        assert set(body["settings"]) == {
            "weighting",
            "confidence",
            "min_irregularities",
            "min_inspections",
        }
    assert {body["as_of"] for body in bodies if "as_of" in body and "month" not in body} == {
        "2030-01-01T00:00:00Z"
    }
    assert bodies[4]["as_of"] == "2026-02-01T00:00:00Z"
    assert bodies[3]["method"] == "wilson"


def test_as_of_must_name_its_time_zone(client: TestClient, rule: dict[str, Any]) -> None:
    response = client.get("/v1/performance/rules?as_of=2026-12-08T10:00:00", headers=ANALYST)

    assert response.status_code == 422


def test_the_power_helper_answers_both_ways(client: TestClient) -> None:
    needed = data(
        client.get(
            "/v1/performance/control-group/power",
            params={"base_rate": "0.03", "half_width": "0.01"},
            headers=ANALYST,
        )
    )
    precision = data(
        client.get(
            "/v1/performance/control-group/power",
            params={"base_rate": "0.03", "inspections": "500"},
            headers=ANALYST,
        )
    )

    assert needed["inspections"] == required_inspections(0.03, 0.01, 0.95)
    assert precision["half_width"] == pytest.approx(half_width(0.03, 500, 0.95))


@pytest.mark.parametrize(
    "params",
    [
        {"base_rate": "0.03"},
        {"base_rate": "0.03", "half_width": "0.01", "inspections": "10"},
        {"base_rate": "1.5", "half_width": "0.01"},
        {"base_rate": "0.03", "half_width": "0.5"},
        {"base_rate": "0.5", "half_width": "0.0000001"},
    ],
    ids=["neither", "both", "rate-above-one", "half-width-too-wide", "beyond-counting"],
)
def test_the_power_helper_refuses_a_question_without_an_answer(
    client: TestClient, params: dict[str, str]
) -> None:
    response = client.get("/v1/performance/control-group/power", params=params, headers=ANALYST)

    assert (response.status_code, error(response)["code"]) == (422, "invalid_request")


@pytest.mark.parametrize(
    "month", [None, "2026-13", "26-01", "2026-1", "3000-01", "0000-01", "9999-12"]
)
def test_the_monitor_answers_only_for_a_calendar_month_that_has_ended(
    client: TestClient, month: str | None
) -> None:
    params = {} if month is None else {"month": month}

    response = client.get(QUALITY, params=params, headers=ANALYST)

    assert (response.status_code, error(response)["code"]) == (422, "invalid_request")


def test_an_unknown_rule_version_is_not_found(client: TestClient) -> None:
    response = client.get("/v1/rules/R-0000000404/versions/1/performance", headers=ANALYST)

    assert (response.status_code, error(response)["code"]) == (404, "not_found")
