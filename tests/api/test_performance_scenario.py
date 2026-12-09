"""An end-to-end scenario with known truth: decide through the API, inspect and sign through the
real inspection and report routes, then check that the statistics' intervals hold the true values.

The population is generated with a fixed seed:

- 30% of declarations are of chapter 64, which the rule flags (orange, documentary); the others
  are of chapter 85, which it does not;
- a flagged declaration is irregular with probability 0.5; one not flagged with probability 0.2
  for an import and 0.08 for an export;
- the policy draws random checks at 40% of imports and 20% of exports, so the weighted base rate
  differs from the unweighted one;
- every flagged declaration outside the control group is inspected; among random checks, flagged
  or not, one in eleven is never inspected and one in thirteen is not performed: non-response, at
  random.

The true values follow from the probabilities and the population's make-up: the base rate is the
mean irregularity probability over every declaration, the lift is 0.5 over it, and the recall is
the flagged declarations' share of it. The seed is fixed, so the outcome is too; a 95% interval
misses its truth one time in twenty, and this seed is one where none does.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.decisions.sampler import uniform_draw
from tests.factories import SEED, declaration_payload, line
from tests.inspections_support import in_force
from tests.statistics_support import ANALYST, cell, inspect, performance
from tests.support import INTEGRATOR, data

SCENARIO_SEED = 20261209
DECLARATIONS = 240
FLAGGED_SHARE = 0.3
PRECISION = 0.5
UNFLAGGED_RATE = {"import": 0.2, "export": 0.08}
RATES = {"NBO:import": 0.4, "NBO:export": 0.2}
POLICY_RANDOM = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow"],
    "rates": RATES,
    "channel": "orange",
    "control_type": "documentary",
}


@dataclass(frozen=True)
class Planned:
    declaration_id: str
    flow: str
    flagged: bool
    irregular: bool

    @property
    def probability(self) -> float:
        return PRECISION if self.flagged else UNFLAGGED_RATE[self.flow]


def _population() -> list[Planned]:
    draw = random.Random(SCENARIO_SEED)  # noqa: S311 - a reproducible simulation, not a secret
    planned = []
    for number in range(DECLARATIONS):
        flow = "import" if number % 2 == 0 else "export"
        flagged = draw.random() < FLAGGED_SHARE
        item = Planned(f"D-SIM-{number:04d}", flow, flagged, irregular=False)
        planned.append(
            Planned(item.declaration_id, flow, flagged, irregular=draw.random() < item.probability)
        )
    return planned


def _decide(client: TestClient, item: Planned) -> dict[str, Any]:
    chapter = "64039900" if item.flagged else "85171300"
    payload = declaration_payload(
        declaration_id=item.declaration_id, flow=item.flow, line_items=[line(1, hs_code=chapter)]
    )
    response = client.post("/v1/decisions", json=payload, headers=INTEGRATOR)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = data(response)
    return result


def _drawn(item: Planned) -> bool:
    """Whether the policy draws the declaration: its draw below its segment's rate."""
    return uniform_draw(SEED, item.declaration_id) < RATES[f"NBO:{item.flow}"]


def _run(client: TestClient, population: list[Planned]) -> dict[str, int]:
    """Decide everything and inspect what was sent to control; count what happened."""
    counted = {"controlled": 0, "skipped": 0, "not_performed": 0, "flagged_missed": 0}
    for number, item in enumerate(population):
        decision = _decide(client, item)
        if decision["control_type"] == "none":
            continue
        counted["controlled"] += 1
        missed = _drawn(item) and number % 11 == 0
        if missed:
            counted["skipped"] += 1
            counted["flagged_missed"] += item.flagged
            continue
        performed = not (_drawn(item) and number % 13 == 0)
        counted["not_performed"] += not performed
        inspect(client, decision["id"], irregular=item.irregular and performed, performed=performed)
    return counted


def _truth(population: list[Planned]) -> dict[str, float]:
    base = sum(item.probability for item in population) / len(population)
    flagged = sum(item.flagged for item in population) / len(population)
    return {
        "base_rate": base,
        "precision": PRECISION,
        "lift": PRECISION / base,
        "recall": flagged * PRECISION / base,
        "selectivity": FLAGGED_SHARE,
    }


def _holds(figure: dict[str, Any], truth: float) -> bool:
    held: bool = figure["status"] == "shown" and figure["lower"] <= truth <= figure["upper"]
    return held


@pytest.fixture(scope="module")
def population() -> list[Planned]:
    return _population()


def test_the_statistics_intervals_hold_the_true_values(
    client: TestClient, population: list[Planned]
) -> None:
    rule = in_force(client, random=POLICY_RANDOM)
    counted = _run(client, population)

    measured = performance(client, rule)
    figures = cell(measured)["all"]
    truth = _truth(population)

    assert counted["skipped"] > counted["flagged_missed"] > 0
    assert counted["not_performed"] > 0
    assert measured["method"] == "hybrid"
    assert {
        name: _holds(figures[name], truth[name])
        for name in ("precision", "base_rate", "lift", "recall")
    } == {
        "precision": True,
        "base_rate": True,
        "lift": True,
        "recall": True,
    }
    assert _holds(measured["selectivity"], truth["selectivity"])
    assert figures["base_rate"]["counts"][0]["effective_n"] is not None
    material = cell(measured)["material_irregularity"]["lift"]["value"]
    assert material == pytest.approx(figures["lift"]["value"])
    response = measured["control_group_response"]
    assert response["events"] < response["n"]


def test_the_control_group_summary_holds_the_true_base_rate(
    client: TestClient, population: list[Planned]
) -> None:
    in_force(client, random=POLICY_RANDOM)
    _run(client, population)

    summary = data(client.get("/v1/performance/control-group", headers=ANALYST))

    (documentary,) = summary["overall"]["by_control_type"]
    assert _holds(documentary["all"], _truth(population)["base_rate"])
    assert [(item["segment"], item["rates"]) for item in summary["segments"]] == [
        ("NBO:export", [0.2]),
        ("NBO:import", [0.4]),
    ]
    assert summary["overall"]["members"] == sum(item["members"] for item in summary["segments"])
