"""``POST /v1/inspections/{id}/suggest``: the core asks the text-to-finding plugin, checks the
answer against the findings list the inspection was opened with, records the exchange as one
event of the inspection, and returns the candidates (P9, ADR 0009)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import QueuePool

from tests.api.test_officer_view import DENIED, _keys
from tests.conftest import FakePluginHosts
from tests.factories import line
from tests.inspections_support import OFFICER, decide, in_force, opened, send
from tests.suggest_support import ANSWER, CANDIDATE, TEXT, ask, events, suggester
from tests.support import data, enabled_plugin, error

RECORDED: dict[str, Any] = {
    "id": "S1",
    "text": TEXT,
    "locale": "en",
    "plugin_id": "text-to-finding",
    "plugin_version": "0.1.0",
    "source": "heuristic",
    "model_version": "heuristic-2",
    "fallback_reason": "no_model_configured",
    "fallback_detail": None,
    "status": "ok",
    "error": None,
    "candidates": [
        {
            "type": "VAL.001",
            "confidence": 0.87,
            "matched_terms": ["too cheap"],
            "prefill": {"found_value": "15000", "comment": TEXT},
            "line_no": 1,
        }
    ],
    "dropped": [],
}


@pytest.fixture
def inspection(client: TestClient) -> dict[str, Any]:
    in_force(client)
    found: dict[str, Any] = opened(client, decide(client)["id"])
    return found


def _without_duration(suggestion: dict[str, Any]) -> dict[str, Any]:
    assert isinstance(suggestion["duration_ms"], int)
    return {key: value for key, value in suggestion.items() if key != "duration_ms"}


def test_the_core_sends_exactly_what_the_contract_says(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)

    response = ask(client, inspection)

    (seen,) = fake.seen
    stored = data(client.get("/v1/taxonomies/1", headers=OFFICER))["document"]
    (summary,) = data(client.get("/v1/taxonomies", headers=OFFICER))
    assert seen.path == "/v1/findings/suggest"
    assert seen.body == {
        "contract_version": "1",
        "request_id": response.headers["X-Request-ID"],
        "text": TEXT,
        "locale": "en",
        "findings_list": {"version": 1, "sha256": summary["document_sha256"], "document": stored},
        "context": {
            "lines": [line(1), line(2)],
            "reasons": [{"kind": "rule", "title": "Footwear, chapter 64"}],
        },
    }


def test_the_core_presents_a_service_token_for_the_plugin(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)

    ask(client, inspection)

    (seen,) = fake.seen
    assert (seen.claims["sub"], seen.claims["aud"], seen.claims["roles"]) == (
        "portorium-core",
        "text-to-finding",
        [],
    )
    assert seen.claims["exp"] - seen.claims["iat"] == 60
    assert seen.headers["Accept-Encoding"] == "identity"


def test_the_exchange_is_recorded_as_one_event_and_the_candidates_returned(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    suggester(client, plugin_hosts)

    response = ask(client, inspection)

    answered = data(response)
    assert response.status_code == 200
    assert answered["sequence"] == inspection["sequence"] + 1
    assert _without_duration(answered["suggestion"]) == RECORDED
    *_, last = events(client, inspection)
    assert (last["sequence"], last["kind"], last["actor"]) == (
        answered["sequence"],
        "suggestion_recorded",
        "officer-flo",
    )
    payload = last["payload"]
    assert payload["suggestion_id"] == "S1"
    assert {k: v for k, v in payload.items() if k not in ("suggestion_id", "duration_ms")} == {
        k: v for k, v in RECORDED.items() if k != "id"
    }
    reread = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))
    assert [_without_duration(s) for s in reread["draft"]["suggestions"]] == [RECORDED]
    assert reread["draft"]["findings"] == []


def test_what_the_findings_list_does_not_accept_is_dropped_and_recorded(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    candidates = [
        {"type": "XYZ.999", "confidence": 0.9},
        CANDIDATE | {"prefill": {"found_value": -3, "colour": "red"}, "line_no": 9},
        {"type": "QTY.003", "confidence": 7},
    ]
    fake.answer = lambda body: httpx.Response(200, json=ANSWER | {"candidates": candidates})

    suggestion = data(ask(client, inspection))["suggestion"]

    assert [(c["type"], c["prefill"], c["line_no"]) for c in suggestion["candidates"]] == [
        ("VAL.001", {}, None)
    ]
    assert suggestion["dropped"] == [
        {"index": 0, "type": "XYZ.999", "field": None, "reason": "unknown_type"},
        {"index": 1, "type": "VAL.001", "field": "line_no", "reason": "no_such_line"},
        {"index": 1, "type": "VAL.001", "field": "found_value", "reason": "invalid_value"},
        {"index": 1, "type": "VAL.001", "field": "colour", "reason": "undeclared_field"},
        {"index": 2, "type": "QTY.003", "field": None, "reason": "invalid_candidate"},
    ]
    assert events(client, inspection)[-1]["payload"]["dropped"] == suggestion["dropped"]


def test_a_fallback_reason_the_core_does_not_know_keeps_the_answer(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    fake.answer = lambda body: httpx.Response(200, json=ANSWER | {"fallback_reason": "quota"})

    suggestion = data(ask(client, inspection))["suggestion"]

    assert (suggestion["status"], suggestion["fallback_reason"], suggestion["fallback_detail"]) == (
        "ok",
        "other",
        "quota",
    )
    assert [candidate["type"] for candidate in suggestion["candidates"]] == ["VAL.001"]


def _slow(body: dict[str, Any]) -> httpx.Response:
    raise httpx.ReadTimeout("slow")


@pytest.mark.parametrize(
    ("answer", "status", "message"),
    [
        (_slow, "timeout", "The plugin did not answer in time."),
        (lambda body: httpx.Response(500, text="stack trace"), "error", "http_500"),
        (
            lambda body: httpx.Response(200, json={"candidates": "none"}),
            "invalid_response",
            "The response did not match the text-to-finding contract.",
        ),
    ],
    ids=["timeout", "error", "invalid-response"],
)
def test_a_failed_call_is_recorded_and_answered_with_no_candidates(
    client: TestClient,
    plugin_hosts: FakePluginHosts,
    inspection: dict[str, Any],
    answer: Any,
    status: str,
    message: str,
) -> None:
    fake = suggester(client, plugin_hosts)
    fake.answer = answer

    response = ask(client, inspection)

    suggestion = data(response)["suggestion"]
    assert response.status_code == 200
    assert (suggestion["status"], suggestion["error"], suggestion["candidates"]) == (
        status,
        message,
        [],
    )
    assert (suggestion["source"], suggestion["model_version"], suggestion["text"]) == (
        None,
        None,
        TEXT,
    )
    assert events(client, inspection)[-1]["kind"] == "suggestion_recorded"
    assert "stack trace" not in response.text


def test_suggestions_are_numbered_in_the_chain_and_need_the_last_event_seen(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    first = data(ask(client, inspection))

    stale = ask(client, inspection)
    second = data(ask(client, inspection | {"sequence": first["sequence"]}, "Two cartons short"))

    assert (error(stale)["code"], error(stale)["details"]) == (
        "inspection_changed",
        {"current_sequence": first["sequence"]},
    )
    assert len(fake.seen) == 2
    assert (first["suggestion"]["id"], second["suggestion"]["id"]) == ("S1", "S2")
    assert second["sequence"] == first["sequence"] + 1
    chain = client.get(f"/v1/inspections/{inspection['id']}/events", headers=OFFICER).json()
    assert chain["meta"] == {"valid": True, "first_invalid_sequence": None}


def test_the_reasons_sent_come_from_the_officer_view_and_hold_nothing_else(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    in_force(client)
    enabled_plugin(client)
    answer = {"model_version": "xgb-7", "signals": [{"name": "p_fraud", "score": 0.83}]}
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    inspection = opened(client, decide(client)["id"])
    fake = suggester(client, plugin_hosts)

    ask(client, inspection)

    (seen,) = fake.seen
    context = seen.body["context"]
    assert context["reasons"] == [
        {"kind": "rule", "title": "Footwear, chapter 64"},
        {"kind": "signal", "signal": "ml-scorer.p_fraud"},
    ]
    keys = set(_keys(context)) | set(seen.body)
    assert [key for key in keys if any(word in key for word in DENIED)] == []
    for leaked in ("score", "rule_id", "triggers", "channel", "control_type", "plugin_calls"):
        assert leaked not in keys


def test_a_change_during_the_call_is_refused_and_holds_no_connection_or_lock(
    client: TestClient,
    app: FastAPI,
    plugin_hosts: FakePluginHosts,
    inspection: dict[str, Any],
) -> None:
    """The plugin answers while the officer writes from another tab. The core held neither a
    database connection nor the inspection's row lock while waiting, so that write goes through
    at once; the suggestion then finds the inspection changed, and nothing of it is recorded."""
    fake = suggester(client, plugin_hosts, timeout_ms=10_000)
    during: dict[str, Any] = {}

    def answer(body: dict[str, Any]) -> httpx.Response:
        pool = app.state.engine.pool
        during["checked_out"] = pool.checkedout() if isinstance(pool, QueuePool) else 0
        note = {"kind": "time_note_added", "note": "Written from another tab."}
        during["write"] = send(client, inspection, note)
        return httpx.Response(200, json=ANSWER)

    fake.answer = answer

    response = ask(client, inspection)

    assert during["checked_out"] == 0
    assert during["write"].status_code == 200
    assert (response.status_code, error(response)["code"]) == (409, "inspection_changed")
    assert error(response)["details"] == {"current_sequence": inspection["sequence"] + 1}
    assert len(fake.seen) == 1
    kinds = [event["kind"] for event in events(client, inspection)]
    assert (kinds[-1], "suggestion_recorded" in kinds) == ("time_note_added", False)
