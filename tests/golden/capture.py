"""Record what this release stores, so later releases can prove they still reproduce it.

Run once per release, before its version is bumped again:

    uv run python -m tests.golden.capture

It drives the API through scenarios that exercise every layer of a decision (rules, a mandatory
floor, rule references and scopes, plugin signals and plugin failures, the random control group,
an amendment and two policy versions), then writes every stored row to
``tests/golden/v<engine version>.json``. An existing snapshot is never overwritten: it is the
record of what that release did. ``tests/api/test_golden_replay.py`` loads each snapshot into an
empty database and requires every decision in it to verify as ``reproduced``.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi.testclient import TestClient

from portorium.decisions.service import ENGINE_VERSION
from tests.conftest import FakePluginHosts, build_app
from tests.factories import SEED, SEED_ID, comparison, declaration_payload, line
from tests.golden.snapshot import GOLDEN_DIR, dump_tables
from tests.support import (
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    data,
    enabled_plugin,
    make_settings,
)

Handler = Callable[[httpx.Request], httpx.Response]

THRESHOLDS = [
    {"signal": "ml-scorer.p_fraud", "at_least": 0.7, "channel": "red", "control_type": "physical"},
    {
        "signal": "ml-scorer.p_fraud",
        "at_least": 0.4,
        "channel": "orange",
        "control_type": "documentary",
    },
    {
        "signal": "value-outlier.low_value_per_kg",
        "at_least": 0.8,
        "channel": "orange",
        "control_type": "scanner",
    },
]
SEGMENTED_RANDOM = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow", "hs_chapter"],
    "rates": {"NBO:import:85": 1.0},
    "channel": "orange",
    "control_type": "documentary",
}
ELECTRONICS = [
    line(hs_code="85171300", customs_value="50000", gross_weight_kg="100", origin_country="CN")
]


def _answer(model_version: str, **scores: float) -> Handler:
    body = {
        "model_version": model_version,
        "signals": [{"name": name, "score": score} for name, score in scores.items()],
    }
    return lambda request: httpx.Response(200, json=body)


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


def _server_error(request: httpx.Request) -> httpx.Response:
    return httpx.Response(500, json={"detail": "boom"})


def _malformed(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"model_version": "vo-0.3.1", "signals": "not-a-list"})


def _rules(client: TestClient) -> None:
    footwear = active_rule(
        client,
        title="New importer, footwear",
        expression={
            "type": "all_of",
            "children": [
                comparison("hs.chapter", "equals", "64"),
                comparison("importer.age_months", "less_than", 12),
            ],
        },
        channel="orange",
        control_type="scanner",
        mandatory=True,
        valid_until=None,
    )
    active_rule(
        client,
        title="Low value per kilogram",
        expression=comparison("derived.value_per_kg", "less_than", 25),
        channel="red",
        control_type="documentary",
    )
    active_rule(
        client,
        title="Footwear from listed origins, not exported",
        expression={
            "type": "all_of",
            "children": [
                {"type": "rule_ref", "rule_id": footwear["rule_id"]},
                {
                    "type": "any_of",
                    "children": [comparison("lines.origin_countries", "in", ["CN", "VN"])],
                },
                {"type": "not", "child": comparison("declaration.flow", "equals", "export")},
            ],
        },
        channel="orange",
        control_type="documentary",
    )
    active_rule(
        client,
        title="Footwear at office MSA",
        expression=comparison("hs.chapter", "equals", "64"),
        channel="red",
        control_type="physical",
        scope_offices=["MSA"],
    )


@dataclass(frozen=True, slots=True)
class Scenario:
    """One decision to take, and what it must give, as a check that it does what its name says."""

    name: str
    declaration: dict[str, Any]
    scorer: Handler
    outlier: Handler
    expected: tuple[str, str, str, bool]
    """Channel, control type, basis layer, and whether the random draw selected it."""


def _low(**scores: float) -> tuple[Handler, Handler]:
    """Plugin answers below every threshold, unless overridden."""
    return (
        _answer("xgb-7", p_fraud=scores.get("p_fraud", 0.1)),
        _answer("vo-0.3.1", low_value_per_kg=scores.get("low_value_per_kg", 0.1)),
    )


UNDER_FIRST_POLICY = [
    Scenario(
        "default-outcome",
        {"declaration_id": "D-GOLD-0001", "line_items": ELECTRONICS},
        *_low(low_value_per_kg=0.2),
        expected=("green", "none", "default", False),
    ),
    Scenario(
        "signal-threshold",
        {"declaration_id": "D-GOLD-0002", "line_items": ELECTRONICS},
        *_low(p_fraud=0.83, low_value_per_kg=0.2),
        expected=("red", "physical", "signals", False),
    ),
    Scenario(
        "rules-with-mandatory-floor",
        {"declaration_id": "D-GOLD-0003"},
        *_low(p_fraud=0.5, low_value_per_kg=0.9),
        expected=("red", "scanner", "rules", False),
    ),
    Scenario(
        "plugin-timeout-and-undeclared-signal",
        {"declaration_id": "D-GOLD-0004", "line_items": ELECTRONICS},
        _timeout,
        _answer("vo-0.3.1", low_value_per_kg=0.85, p_extra=0.9),
        expected=("orange", "scanner", "signals", False),
    ),
    Scenario(
        "plugin-error-and-invalid-response",
        {"declaration_id": "D-GOLD-0005", "line_items": ELECTRONICS},
        _server_error,
        _malformed,
        expected=("green", "none", "default", False),
    ),
    Scenario(
        "amendment",
        {
            "declaration_id": "D-GOLD-0003",
            "version": 2,
            "line_items": [line(customs_value="20000")],
        },
        *_low(p_fraud=0.5),
        expected=("orange", "scanner", "rules", False),
    ),
    Scenario(
        "office-scoped-rule",
        {"declaration_id": "D-GOLD-0007", "office": "MSA"},
        *_low(),
        expected=("red", "physical", "rules", False),
    ),
]

UNDER_SECOND_POLICY = [
    Scenario(
        "random-selection-by-segment",
        {"declaration_id": "D-GOLD-0008", "line_items": ELECTRONICS},
        *_low(),
        expected=("orange", "documentary", "default", True),
    ),
    Scenario(
        "random-segment-not-selected",
        {"declaration_id": "D-GOLD-0009", "office": "MSA", "line_items": ELECTRONICS},
        *_low(),
        expected=("green", "none", "default", False),
    ),
]


def _decide(client: TestClient, hosts: FakePluginHosts, scenario: Scenario) -> dict[str, str]:
    hosts.handlers["ml-scorer.test"] = scenario.scorer
    hosts.handlers["value-outlier.test"] = scenario.outlier
    payload = declaration_payload(**scenario.declaration)
    response = client.post("/v1/decisions", json=payload, headers=INSPECTING_CONNECTOR)
    assert response.status_code == 201, response.text
    decision = data(response)
    result = decision["result"]
    basis, selected = result["basis"]["layer"], result["random"]["selected"]
    got = (decision["channel"], decision["control_type"], basis, selected)
    assert got == scenario.expected, f"{scenario.name}: expected {scenario.expected}, got {got}"
    return {"scenario": scenario.name, "id": decision["id"]}


def capture() -> dict[str, Any]:
    hosts = FakePluginHosts()
    settings = make_settings()
    app = build_app(settings, httpx.Client(transport=httpx.MockTransport(hosts)))
    decisions = []
    with TestClient(app) as client:
        active_policy(client, signal_thresholds=THRESHOLDS)
        enabled_plugin(client)
        enabled_plugin(
            client,
            id="value-outlier",
            name="Value outlier",
            version="0.3.1",
            base_url="http://value-outlier.test",
            signals=["low_value_per_kg"],
        )
        _rules(client)
        decisions += [_decide(client, hosts, scenario) for scenario in UNDER_FIRST_POLICY]
        active_policy(client, signal_thresholds=THRESHOLDS, random=SEGMENTED_RANDOM)
        decisions += [_decide(client, hosts, scenario) for scenario in UNDER_SECOND_POLICY]
        # Inside the client's lifetime: shutting the app down discards the in-memory database.
        tables = dump_tables(app.state.engine)
    return {
        "engine_version": ENGINE_VERSION,
        "sampling_seed": SEED.decode(),
        "sampling_seed_id": SEED_ID,
        "decisions": decisions,
        "tables": tables,
    }


def main() -> int:
    target = GOLDEN_DIR / f"v{ENGINE_VERSION}.json"
    if target.exists():
        sys.stderr.write(f"{target.name} already exists; a snapshot is never overwritten.\n")
        return 1
    snapshot = capture()
    target.write_text(json.dumps(snapshot, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    sys.stdout.write(f"Wrote {target.name}: {len(snapshot['decisions'])} decisions.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
