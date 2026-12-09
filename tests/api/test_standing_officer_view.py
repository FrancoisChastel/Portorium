"""Officers see that a control stands, never what it holds nor whether it decided (ADR 0015).

A version held at its standing has a reason of kind ``standing``, "control stands since version
N", whenever there is a standing: also when the version's own content or the draw would have given
the same outcome. Showing it only when it raised the outcome would tell a random check from an
amendment, and showing its channel or control type would tell a draw from a rule (ADR 0013).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
from fastapi.testclient import TestClient

from portorium.decisions.sampler import uniform_draw
from tests.factories import SEED, declaration_payload, line
from tests.support import (
    AUDITOR,
    INTEGRATOR,
    VERIFIER,
    active_policy,
    active_rule,
    data,
)

RATE = 0.5
DRAWN_IN_64_AND_62 = {
    "default_rate": 0.0,
    "segment_by": ["office", "flow", "hs_chapter"],
    "rates": {"NBO:import:64": RATE, "NBO:import:62": RATE},
    "channel": "orange",
    "control_type": "documentary",
}
"""Footwear (64) and clothing (62) are drawn; knitted clothing (61) is not."""
DENIED: tuple[str, ...] = (
    *("baseline", "basis", "random", "seed", "selected", "rate", "draw", "segment"),
    *("recommend", "mandatory", "at_least", "evaluated_rules", "unheld", "channel_"),
)


def _drawn() -> Iterator[str]:
    for number in range(1, 1000):
        declaration_id = f"D-2026-{number:06d}"
        if uniform_draw(SEED, declaration_id) < RATE:
            yield declaration_id


def _decide(client: TestClient, declaration_id: str, version: int, chapter: str) -> dict[str, Any]:
    lines = [line(hs_code=f"{chapter}039900")]
    payload = declaration_payload(declaration_id=declaration_id, version=version, line_items=lines)
    response = client.post("/v1/decisions", json=payload, headers=INTEGRATOR)
    assert response.status_code == 201, response.text
    decided: dict[str, Any] = data(response)
    return decided


def _officer(client: TestClient, decision_id: str) -> httpx.Response:
    response: httpx.Response = client.get(f"/v1/decisions/{decision_id}", headers=VERIFIER)
    assert response.status_code == 200, response.text
    return response


def _masked(response: httpx.Response) -> bytes:
    view = data(response)
    body = response.content
    for value in (view["id"], view["declaration_id"], view["decided_at"]):
        body = body.replace(value.encode(), b"<masked>")
    return body


def _keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, nested in value.items():
            yield key
            yield from _keys(nested)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_a_held_version_is_shown_with_its_standing_and_nothing_it_holds(
    client: TestClient,
) -> None:
    active_policy(client)
    rule = active_rule(client, channel="red", control_type="physical")
    first = _decide(client, "D-1", 1, "64")
    amended = _decide(client, "D-1", 2, "61")

    view = data(_officer(client, amended["id"]))
    earlier = data(_officer(client, first["id"]))

    assert (view["channel"], view["control_type"]) == ("red", "physical")
    assert view["reasons"] == [{"kind": "standing", "since_version": 1}]
    assert {key for key in _keys(view) for term in DENIED if term in key} == set()
    assert [reason["rule_id"] for reason in earlier["reasons"]] == [rule["rule_id"]]


def test_the_standing_is_shown_also_when_the_version_s_own_rule_gives_the_same_outcome(
    client: TestClient,
) -> None:
    active_policy(client)
    active_rule(client, channel="red", control_type="physical")
    _decide(client, "D-1", 1, "64")
    again = _decide(client, "D-1", 2, "64")

    view = data(_officer(client, again["id"]))
    full = data(client.get(f"/v1/decisions/{again['id']}", headers=AUDITOR))

    assert full["result"]["unheld"] == full["result"]["outcome"]
    assert [reason["kind"] for reason in view["reasons"]] == ["rule", "standing"]


def test_officer_views_do_not_differ_whether_the_standing_or_the_draw_kept_the_control(
    client: TestClient,
) -> None:
    """Two declarations drawn at version 1. One is amended into a segment that is not drawn, so
    only its standing keeps it controlled; the other into one that is, so the draw alone would
    give the same outcome. Apart from ids and timestamps, the officer sees the same bytes."""
    active_policy(client, random=DRAWN_IN_64_AND_62)
    held_only, drawn_again = next(ids := _drawn()), next(ids)
    _decide(client, held_only, 1, "64")
    _decide(client, drawn_again, 1, "64")
    held = _decide(client, held_only, 2, "61")
    drawn = _decide(client, drawn_again, 2, "62")
    full = [
        data(client.get(f"/v1/decisions/{one['id']}", headers=AUDITOR))["result"]
        for one in (held, drawn)
    ]
    assert [one["random"]["selected"] for one in full] == [False, True]
    assert [one["unheld"]["channel"] for one in full] == ["green", "orange"]

    views = [_officer(client, one["id"]) for one in (held, drawn)]

    assert _masked(views[0]) == _masked(views[1])
    assert data(views[0])["reasons"] == [{"kind": "standing", "since_version": 1}]
    for view in views:
        values = data(view)
        assert {key for key in _keys(values) for term in DENIED if term in key} == set()
        assert not any(isinstance(value, bool) for value in values.values())
