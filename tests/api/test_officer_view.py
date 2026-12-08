"""The officer view of a decision does not label random checks (ADR 0013).

It tells the officer what to check: the outcome, the rule hits and met signal thresholds, and the
services that failed. Nothing in it may depend on whether the random control group selected the
declaration. A controlled declaration with no reason can still be inferred to be a random check;
that is accepted and documented.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.sampler import uniform_draw
from tests.conftest import FakePluginHosts, build_app
from tests.factories import SEED, SEED_ID, declaration_payload
from tests.golden.snapshot import load_tables, read_snapshot, snapshot_paths
from tests.support import (
    ADMIN,
    INSPECTING_CONNECTOR,
    INTEGRATOR,
    VERIFIER,
    active_policy,
    active_rule,
    bearer,
    data,
    enabled_plugin,
    error,
    make_settings,
    tampering,
)

RATE = 0.5
RANDOM = {"default_rate": RATE, "channel": "orange", "control_type": "documentary"}
"""The random outcome equals the default rule's recommendation, so a selection changes nothing."""
DECIDING_OFFICER = bearer("officer-connector", "integrator", "verifier")
DENIED = (
    "baseline",
    "basis",
    "random",
    "seed",
    "selected",
    "rate",
    "draw",
    "segment",
    "recommend",
    "mandatory",
    "at_least",
    "evaluated_rules",
)
ASSISTANT = {
    "id": "legal-assistant",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://legal.test",
}


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


def _services(client: TestClient, plugin_hosts: FakePluginHosts) -> None:
    """A scorer whose signal meets the orange threshold, and a service that times out."""
    enabled_plugin(client)
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": 0.5}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    enabled_plugin(
        client,
        id="value-outlier",
        name="Value outlier",
        base_url="http://value-outlier.test",
        signals=["low_value_per_kg"],
    )
    plugin_hosts.handlers["value-outlier.test"] = _timeout


def _declaration_ids(selected: bool) -> Iterator[str]:
    for number in range(1, 1000):
        declaration_id = f"D-2026-{number:06d}"
        if (uniform_draw(SEED, declaration_id) < RATE) is selected:
            yield declaration_id


def _setup(client: TestClient, plugin_hosts: FakePluginHosts) -> dict[str, Any]:
    _services(client, plugin_hosts)
    active_policy(client, random=RANDOM)
    rule: dict[str, Any] = active_rule(client)
    return rule


def _masked(response: httpx.Response, view: dict[str, Any]) -> bytes:
    """The raw response with what must differ between two decisions blanked out."""
    body = response.content
    for value in (view["id"], view["declaration_id"], view["decided_at"]):
        body = body.replace(value.encode(), b"<masked>")
    return body


def test_officer_is_told_the_outcome_the_reasons_and_the_services_that_failed(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    rule = _setup(client, plugin_hosts)
    created = data(client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR))

    view = data(client.get(f"/v1/decisions/{created['id']}", headers=VERIFIER))

    assert view == {
        "id": created["id"],
        "declaration_id": "D-2026-000001",
        "declaration_version": 1,
        "decided_at": created["decided_at"],
        "channel": "orange",
        "control_type": "documentary",
        "reasons": [
            {
                "kind": "rule",
                "rule_id": rule["rule_id"],
                "version": 1,
                "title": "Footwear, chapter 64",
                "triggers": [
                    {"field": "hs.chapter", "op": "equals", "expected": "64", "actual": "64"}
                ],
            },
            {
                "kind": "signal",
                "signal": "ml-scorer.p_fraud",
                "plugin_id": "ml-scorer",
                "score": 0.5,
            },
        ],
        "services_unavailable": ["value-outlier"],
    }


def test_controlled_declaration_with_no_reason_is_shown_with_an_empty_list(
    client: TestClient,
) -> None:
    """This is the inference ADR 0013 accepts: nothing else is said about it."""
    active_policy(
        client, random={"default_rate": 1.0, "channel": "red", "control_type": "physical"}
    )
    created = data(client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR))

    view = data(client.get(f"/v1/decisions/{created['id']}", headers=VERIFIER))

    assert (view["channel"], view["control_type"]) == ("red", "physical")
    assert (view["reasons"], view["services_unavailable"]) == ([], [])


def test_officer_views_do_not_differ_when_only_the_random_draw_differs(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    """Two identical declarations under the same policy. The draw selects one; its baseline is
    already at the random outcome, so both get the same outcome. Apart from ids and timestamps,
    every officer-facing response must be the same bytes."""
    _setup(client, plugin_hosts)
    ids = (next(_declaration_ids(selected=True)), next(_declaration_ids(selected=False)))
    created = [
        client.post(
            "/v1/decisions", json=declaration_payload(declaration_id=one), headers=DECIDING_OFFICER
        )
        for one in ids
    ]
    views = [data(response) for response in created]
    full = [
        data(client.get(f"/v1/decisions/{view['id']}", headers=INSPECTING_CONNECTOR))
        for view in views
    ]
    assert [one["result"]["random"]["selected"] for one in full] == [True, False]
    assert [(one["channel"], one["baseline_channel"]) for one in full] == [("orange", "orange")] * 2

    responses = {
        "create": created,
        "get": [client.get(f"/v1/decisions/{view['id']}", headers=VERIFIER) for view in views],
        "list": [
            client.get("/v1/decisions", params={"declaration_id": one}, headers=VERIFIER)
            for one in ids
        ],
    }

    for pair in responses.values():
        selected, not_selected = (
            _masked(response, view) for response, view in zip(pair, views, strict=True)
        )
        assert selected == not_selected
    assert views[0]["reasons"] != []


def _keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, nested in value.items():
            yield key
            yield from _keys(nested)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def _delegated(client: TestClient, *roles: str) -> dict[str, str]:
    issued = client.post("/v1/plugins/legal-assistant/token", headers=bearer("officer", *roles))
    assert issued.status_code == 200, issued.text
    return {"Authorization": f"Bearer {data(issued)['token']}"}


def test_no_officer_facing_key_names_anything_about_selection(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    _setup(client, plugin_hosts)
    enabled_plugin(client, **ASSISTANT)
    selected_id = next(_declaration_ids(selected=True))
    payload = declaration_payload(declaration_id=selected_id)
    officers = [
        VERIFIER,
        bearer("officer", "verifier", "rule_author"),
        bearer("officer", "verifier", "auditor"),
        bearer("officer", "verifier", "risk_admin"),
        _delegated(client, "verifier"),
        _delegated(client, "verifier", "rule_author"),
    ]

    created = client.post("/v1/decisions", json=payload, headers=DECIDING_OFFICER)
    replayed = client.post("/v1/decisions", json=payload, headers=DECIDING_OFFICER)
    decision_id = data(created)["id"]
    responses = [created, replayed]
    for headers in officers:
        responses.append(client.get(f"/v1/decisions/{decision_id}", headers=headers))
        responses.append(
            client.get("/v1/decisions", params={"declaration_id": selected_id}, headers=headers)
        )

    for response in responses:
        assert response.status_code in (200, 201), response.text
        leaked = {key for key in _keys(data(response)) for term in DENIED if term in key}
        assert leaked == set()
        assert SEED_ID not in response.text
        assert "NBO:import" not in response.text
    assert data(responses[0])["reasons"] != []


@pytest.mark.parametrize("path", snapshot_paths(), ids=lambda path: path.stem)
def test_every_decision_stored_by_an_earlier_release_has_an_officer_view(path: Path) -> None:
    snapshot = read_snapshot(path)
    app = build_app(make_settings())
    load_tables(app.state.engine, snapshot["tables"])

    with TestClient(app) as client:
        views = [
            client.get(f"/v1/decisions/{decision['id']}", headers=VERIFIER)
            for decision in snapshot["decisions"]
        ]

    for response in views:
        assert response.status_code == 200, response.text
        assert {key for key in _keys(data(response)) for term in DENIED if term in key} == set()


def test_officer_view_is_refused_when_the_decisions_policy_is_missing(
    client: TestClient, db: Session
) -> None:
    """Without its policy the reasons cannot be filtered, so nothing is shown."""
    active_policy(client)
    created = data(client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR))
    with tampering(db):
        db.delete(db.get(PolicyVersion, created["policy_version"]))

    response = client.get(f"/v1/decisions/{created['id']}", headers=VERIFIER)
    full = client.get(f"/v1/decisions/{created['id']}", headers=ADMIN)

    assert response.status_code == 500
    assert error(response)["code"] == "internal_error"
    assert full.status_code == 200
