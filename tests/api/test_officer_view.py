"""The officer view of a decision does not label random checks (ADR 0013).

It tells the officer what to check: the outcome, the rule hits and met signal thresholds, and the
services that failed. Nothing in it may depend on whether the random control group selected the
declaration. Two exposures are accepted and documented, and pinned here so that a change to them
is deliberate:

- an outcome stricter than its reasons would usually give, such as a controlled declaration with
  no reason, can be inferred to be a random check;
- an officer who also holds a role that reads rules, policies, the audit log or verification can
  reconstruct the baseline there. The control is a separate officer account with only the
  ``verifier`` role.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from portorium.decisions.sampler import uniform_draw
from tests.conftest import FakePluginHosts, build_app
from tests.factories import SEED, SEED_ID, declaration_payload
from tests.golden.snapshot import load_tables, read_snapshot, snapshot_paths
from tests.support import (
    AUDITOR,
    INSPECTING_CONNECTOR,
    INTEGRATOR,
    VERIFIER,
    active_policy,
    active_rule,
    bearer,
    data,
    enabled_plugin,
    make_settings,
)

RATE = 0.3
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


def _leaves(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for nested in value.values():
            yield from _leaves(nested)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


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
    draw = data(client.get(f"/v1/decisions/{decision_id}", headers=AUDITOR))["result"]["random"]
    assert (draw["selected"], draw["seed_id"], draw["segment"]) == (True, SEED_ID, "NBO:import")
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
        values = list(_leaves(data(response)))
        texts = [value for value in values if isinstance(value, str)]
        numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
        assert not any(draw["seed_id"] in text or draw["segment"] in text for text in texts)
        assert draw["rate"] not in numbers
        assert draw["draw"] not in numbers
        assert not any(isinstance(value, bool) for value in values)
    assert data(responses[0])["reasons"] != []


def _named(reasons: list[dict[str, Any]], kind: str, field: str) -> set[str]:
    return {reason[field] for reason in reasons if reason["kind"] == kind}


@pytest.mark.parametrize("path", snapshot_paths(), ids=lambda path: path.stem)
def test_every_decision_stored_by_an_earlier_release_has_reasons_that_match_its_basis(
    path: Path,
) -> None:
    """The reasons are computed apart from the engine. On every stored decision they are empty
    exactly when nothing but the default called for an outcome, and they name what decided it."""
    snapshot = read_snapshot(path)
    app = build_app(make_settings())
    load_tables(app.state.engine, snapshot["tables"])

    with TestClient(app) as client:
        pairs = [
            (
                client.get(f"/v1/decisions/{decision['id']}", headers=VERIFIER),
                data(client.get(f"/v1/decisions/{decision['id']}", headers=AUDITOR)),
            )
            for decision in snapshot["decisions"]
        ]

    for response, full in pairs:
        assert response.status_code == 200, response.text
        assert {key for key in _keys(data(response)) for term in DENIED if term in key} == set()
        reasons, basis = data(response)["reasons"], full["result"]["basis"]
        assert (reasons == []) is (basis["layer"] == "default")
        assert set(basis["rule_ids"]) <= _named(reasons, "rule", "rule_id")
        assert set(basis["signals"]) <= _named(reasons, "signal", "signal")
    layers = {full["result"]["basis"]["layer"] for _, full in pairs}
    assert layers == {"default", "rules", "signals"}


# --- A known exposure: officers who hold another role --------------------------------------

DOORS = ("rule version", "active policy", "audit log", "verification")
RULES_AND_POLICY = {"rule version", "active policy"}
EXPOSURE = [
    (("verifier",), False, set()),
    (("verifier",), True, set()),
    (("verifier", "rule_author"), False, RULES_AND_POLICY),
    (("verifier", "rule_approver"), False, RULES_AND_POLICY),
    (("verifier", "auditor"), False, set(DOORS)),
    (("verifier", "risk_admin"), False, set(DOORS)),
    (("verifier", "rule_author"), True, RULES_AND_POLICY),
    (("verifier", "auditor"), True, RULES_AND_POLICY),
    (("verifier", "risk_admin"), True, RULES_AND_POLICY),
]
"""Which routes outside the decision routes each officer can reach. A delegated token never
reaches more than its user: a plain officer's token reaches none of them."""


@pytest.fixture
def raised(client: TestClient) -> dict[str, Any]:
    """The rule recommends orange/documentary; the draw raises the outcome to red/physical."""
    active_policy(
        client, random={"default_rate": 1.0, "channel": "red", "control_type": "physical"}
    )
    active_rule(client)
    decision: dict[str, Any] = data(
        client.post("/v1/decisions", json=declaration_payload(), headers=INTEGRATOR)
    )
    return decision


def _doors(decision: dict[str, Any], reason: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return {
        "rule version": ("GET", f"/v1/rules/{reason['rule_id']}/versions/{reason['version']}"),
        "active policy": ("GET", "/v1/policies/active"),
        "audit log": ("GET", f"/v1/audit?entity_type=decision&entity_id={decision['id']}"),
        "verification": ("POST", f"/v1/decisions/{decision['id']}/verify"),
    }


@pytest.mark.parametrize(
    ("roles", "delegated", "reachable"),
    EXPOSURE,
    ids=[("delegated-" if d else "") + "+".join(r) for r, d, _ in EXPOSURE],
)
def test_known_exposure_officer_with_another_role_reaches_routes_that_reveal_the_draw(
    client: TestClient,
    raised: dict[str, Any],
    roles: tuple[str, ...],
    delegated: bool,
    reachable: set[str],
) -> None:
    enabled_plugin(client, **ASSISTANT)
    headers = _delegated(client, *roles) if delegated else bearer("officer", *roles)

    view = data(client.get(f"/v1/decisions/{raised['id']}", headers=headers))
    (reason,) = view["reasons"]
    statuses = {
        door: client.request(method, path, headers=headers).status_code
        for door, (method, path) in _doors(raised, reason).items()
    }

    assert "result" not in view
    assert {door for door, status in statuses.items() if status == 200} == reachable
    assert {status for door, status in statuses.items() if door not in reachable} <= {403}


def test_known_exposure_those_routes_let_an_officer_reconstruct_the_baseline(
    client: TestClient, raised: dict[str, Any]
) -> None:
    """What account separation protects: with every route open, the officer view's silence
    about the draw is undone."""
    headers = bearer("officer", "verifier", "risk_admin")
    view = data(client.get(f"/v1/decisions/{raised['id']}", headers=headers))
    doors = _doors(raised, view["reasons"][0])

    rule = data(client.request(*doors["rule version"], headers=headers))
    policy = data(client.request(*doors["active policy"], headers=headers))
    (entry,) = data(client.request(*doors["audit log"], headers=headers))

    assert (view["channel"], view["control_type"]) == ("red", "physical")
    assert (rule["channel"], rule["control_type"]) == ("orange", "documentary")
    random = policy["document"]["random"]
    assert (random["channel"], random["control_type"]) == ("red", "physical")
    details = entry["details"]
    assert (details["baseline_channel"], details["baseline_control_type"]) == (
        "orange",
        "documentary",
    )
