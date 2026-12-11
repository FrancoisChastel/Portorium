"""Reading and searching declarations do not label random checks for an officer (ADR 0013).

An officer gets each version in the officer view, what an inspection would follow, the latest
snapshot and where the inspection stands: the same denylist as the officer view of a decision
applies to every response, and two declarations that differ only by the random draw give the same
responses once identifiers and times are masked. Search results carry no reason and no count of
reasons.

They are not blind, and one more case of the inference ADR 0013 accepts is pinned here, so that a
change to it is deliberate: after its report, an amendment brings a declaration back to the
waiting list exactly when its own outcome is a control, which, when the amendment has no reason of
its own, the draw gave it (ADR 0015).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from portorium.decisions.sampler import uniform_draw
from tests.api.test_officer_view import DENIED, _keys, _leaves
from tests.factories import SEED, line
from tests.inspections_support import OFFICER, active_settings, active_taxonomy, decide, opened
from tests.reports_support import ready, signed
from tests.support import (
    AUDITOR,
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    bearer_at,
    data,
    enabled_plugin,
)

RATE = 0.3
RANDOM = {"default_rate": RATE, "channel": "orange", "control_type": "documentary"}
"""The random outcome equals the rule's recommendation, so a selection changes nothing."""
VARYING = {"id", "declaration_id", "decided_at", "waiting_since", "inspection_id"}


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
    """Two controlled declarations at NBO, one the draw selected and one it did not."""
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
    return decisions


def _delegated(client: TestClient) -> dict[str, str]:
    enabled_plugin(
        client, id="legal-assistant", kind="assistant", signals=[], base_url="http://legal.test"
    )
    issued = client.post(
        "/v1/plugins/legal-assistant/token", headers=bearer_at("NBO", "officer-kim", "verifier")
    )
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def _responses(client: TestClient, declaration_id: str, headers: dict[str, str]) -> list[Any]:
    read = client.get(f"/v1/declarations/{declaration_id}", headers=headers)
    found = client.get("/v1/declarations", params={"q": declaration_id}, headers=headers)
    return [data(read), data(found)]


def test_declarations_do_not_differ_when_only_the_random_draw_differs(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    before = [_responses(client, one["declaration_id"], OFFICER) for one in pair]
    for one in pair:
        opened(client, one["id"])
    after = [_responses(client, one["declaration_id"], OFFICER) for one in pair]

    assert _masked(before[0]) == _masked(before[1])
    assert _masked(after[0]) == _masked(after[1])
    assert before[0][0]["instruction"]["reasons"] != []


def test_no_declaration_response_names_anything_about_selection(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    selected = pair[0]
    full = data(client.get(f"/v1/decisions/{selected['id']}", headers=AUDITOR))
    draw = full["result"]["random"]
    responses = [
        *_responses(client, selected["declaration_id"], OFFICER),
        *_responses(client, selected["declaration_id"], _delegated(client)),
    ]

    for response in responses:
        assert {key for key in _keys(response) for term in DENIED if term in key} == set()
        values = list(_leaves(response))
        texts = [value for value in values if isinstance(value, str)]
        numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
        assert not any(draw["seed_id"] in text or draw["segment"] in text for text in texts)
        assert draw["rate"] not in numbers
        assert draw["draw"] not in numbers
        assert not any(isinstance(value, bool) for value in values)


AMENDED_OUT = [line(1, hs_code="61091000", description="Cotton T-shirts")]
"""Chapter 61: out of the footwear rule."""


def _without_status(value: Any) -> Any:
    """A masked response without where the inspection stands."""
    masked = _masked(value)
    if isinstance(masked, dict) and "inspection" in masked:
        masked = {**masked, "inspection": "<status>"}
    if isinstance(masked, list):
        masked = [{**item, "inspection_status": "<status>"} for item in masked]
    return masked


def test_an_amendment_after_the_report_comes_back_to_wait_exactly_when_the_draw_selects_it(
    client: TestClient, pair: list[dict[str, Any]]
) -> None:
    """The accepted inference, pinned: both declarations are reported on version 1 and amended
    out of the rule in version 2, which no reason of its own controls. Only the one the draw
    selects (the draw is the same for every version) is a control of its own, and waits again;
    nothing else in what an officer reads differs."""
    for decision in pair:
        signed(client, ready(client, opened(client, decision["id"])))
        decide(client, declaration_id=decision["declaration_id"], version=2, line_items=AMENDED_OUT)
    reads = [_responses(client, one["declaration_id"], OFFICER) for one in pair]

    assert [read["inspection"]["status"] for read, _ in reads] == ["waiting", "signed"]
    assert [found[0]["inspection_status"] for _, found in reads] == ["waiting", "signed"]
    assert [
        [reason["kind"] for reason in read["versions"][0]["decision"]["reasons"]]
        for read, _ in reads
    ] == [["standing"], ["standing"]]
    assert _without_status(reads[0][0]) == _without_status(reads[1][0])
    assert _without_status(reads[0][1]) == _without_status(reads[1][1])
