"""An inspection never tells an officer whether its declaration was a random check (ADR 0013).

It embeds the officer view of its decision, never the full view, whoever reads it: no baseline,
no basis, no draw and no reason's recommendation. The same denylist as the officer view of a
decision applies to every inspection response, and two inspections whose decisions differ only by
the random draw give the same responses once identifiers, hashes and times are masked.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.decisions.sampler import uniform_draw
from tests.api.test_officer_view import DENIED, _keys, _leaves
from tests.factories import SEED
from tests.inspections_support import (
    OFFICER,
    active_settings,
    active_taxonomy,
    decide,
    opened,
    send,
)
from tests.support import (
    ADMIN,
    AUDITOR,
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    bearer,
    data,
    enabled_plugin,
)

RATE = 0.3
RANDOM = {"default_rate": RATE, "channel": "orange", "control_type": "documentary"}
"""The random outcome equals the rule's recommendation, so a selection changes nothing."""
VARYING = {
    "id",
    "decision_id",
    "controlling_decision_id",
    "declaration_id",
    "decided_at",
    "waiting_since",
    "opened_at",
    "updated_at",
    "at",
    "hash",
    "previous_hash",
    "active_seconds",
}


def _declaration_ids(selected: bool) -> Iterator[str]:
    for number in range(1, 1000):
        declaration_id = f"D-2026-{number:06d}"
        if (uniform_draw(SEED, declaration_id) < RATE) is selected:
            yield declaration_id


def _masked(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "<masked>" if key in VARYING else _masked(nested) for key, nested in value.items()
        }
    if isinstance(value, list):
        return [_masked(item) for item in value]
    return value


@pytest.fixture
def pair(client: TestClient) -> list[dict[str, Any]]:
    """Two inspections, on a decision the draw selected and on one it did not."""
    active_policy(client, random=RANDOM)
    active_rule(client)
    active_taxonomy(client)
    active_settings(client)
    ids = (next(_declaration_ids(selected=True)), next(_declaration_ids(selected=False)))
    decisions = [decide(client, declaration_id=one) for one in ids]
    full = [
        data(client.get(f"/v1/decisions/{one['id']}", headers=INSPECTING_CONNECTOR))
        for one in decisions
    ]
    assert [one["result"]["random"]["selected"] for one in full] == [True, False]
    assert [one["control_type"] for one in full] == ["documentary", "documentary"]
    return [opened(client, one["id"]) for one in decisions]


def _responses(client: TestClient, inspection: dict[str, Any]) -> dict[str, Any]:
    written = send(client, inspection, {"kind": "time_note_added", "note": "Arrived."})
    path = f"/v1/inspections/{inspection['id']}"
    return {
        "written": data(written),
        "read": data(client.get(path, headers=OFFICER)),
        "events": data(client.get(f"{path}/events", headers=OFFICER)),
    }


def test_inspections_do_not_differ_when_only_the_random_draw_differs(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    selected, not_selected = (_responses(client, inspection) for inspection in pair)
    listed = data(client.get("/v1/inspections", params={"status": "open"}, headers=OFFICER))

    assert _masked(pair[0]) == _masked(pair[1])
    assert _masked(selected) == _masked(not_selected)
    assert _masked(listed[0]) == _masked(listed[1])
    assert pair[0]["decision"]["reasons"] != []


def _delegated(client: TestClient, *roles: str) -> dict[str, str]:
    enabled_plugin(
        client, id="legal-assistant", kind="assistant", signals=[], base_url="http://legal.test"
    )
    issued = client.post("/v1/plugins/legal-assistant/token", headers=bearer("officer", *roles))
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def test_no_inspection_response_names_anything_about_selection_whoever_reads_it(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    selected = pair[0]
    full = data(client.get(f"/v1/decisions/{selected['decision_id']}", headers=AUDITOR))
    draw = full["result"]["random"]
    readers = [
        OFFICER,
        AUDITOR,
        ADMIN,
        bearer("officer", "integrator", "verifier"),
        _delegated(client, "verifier"),
    ]
    path = f"/v1/inspections/{selected['id']}"
    responses = [_responses(client, selected)["written"]]
    for headers in readers:
        responses.append(data(client.get(path, headers=headers)))
        responses.append(data(client.get(f"{path}/events", headers=headers)))
        responses.append(
            data(client.get("/v1/inspections", params={"status": "open"}, headers=headers))
        )

    for response in responses:
        assert {key for key in _keys(response) for term in DENIED if term in key} == set()
        values = list(_leaves(response))
        texts = [value for value in values if isinstance(value, str)]
        numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
        assert not any(draw["seed_id"] in text or draw["segment"] in text for text in texts)
        assert draw["rate"] not in numbers
        assert draw["draw"] not in numbers
