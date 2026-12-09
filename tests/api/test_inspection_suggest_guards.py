"""Who may ask for suggestions, which plugin answers, and how a candidate becomes a finding.

Asking is a write: only the owner of an open inspection, with ``outcomes:record``, within their
office, having seen its last event. Exactly one enabled plugin may serve text to finding; with
none or several, nothing is called and nothing is recorded. A candidate becomes a finding only
when the officer adds it, naming the suggestion and the candidate.
"""

from __future__ import annotations

import copy
import dataclasses
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from portorium.inspections import suggestions
from portorium.plugins.orm import Plugin
from tests.conftest import FakePluginHosts
from tests.inspections_support import (
    ELSEWHERE,
    OFFICER,
    OTHER_OFFICER,
    act,
    decide,
    in_force,
    opened,
    send,
)
from tests.reports_support import ready, signed
from tests.suggest_support import SUGGESTER, TEXT, ask, events, suggester
from tests.support import ADMIN, AUDITOR, data, enabled_plugin, error, make_settings


@pytest.fixture
def inspection(client: TestClient) -> dict[str, Any]:
    in_force(client)
    found: dict[str, Any] = opened(client, decide(client)["id"])
    return found


# --- which plugin ----------------------------------------------------------------------------


def test_with_no_plugin_for_text_to_finding_nothing_is_called_or_recorded(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    enabled_plugin(client, **(SUGGESTER | {"capabilities": []}))

    refused = ask(client, inspection)

    assert (refused.status_code, error(refused)["code"]) == (409, "text_to_finding_unavailable")
    assert events(client, inspection)[-1]["sequence"] == inspection["sequence"]


def test_with_two_plugins_for_text_to_finding_none_is_called(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    enabled_plugin(client, **(SUGGESTER | {"id": "another-suggester"}))

    refused = ask(client, inspection)
    client.post("/v1/plugins/another-suggester/disable", json={"reason": "one"}, headers=ADMIN)
    answered = ask(client, inspection)

    assert (refused.status_code, error(refused)["code"]) == (409, "text_to_finding_ambiguous")
    assert error(refused)["details"] == {"plugin_ids": ["another-suggester", "text-to-finding"]}
    assert len(fake.seen) == 1
    assert data(answered)["suggestion"]["id"] == "S1"


def test_a_disabled_plugin_is_never_asked(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    client.post("/v1/plugins/text-to-finding/disable", json={"reason": "drift"}, headers=ADMIN)

    refused = ask(client, inspection)

    assert error(refused)["code"] == "text_to_finding_unavailable"
    assert fake.seen == []


def test_a_plugin_whose_host_left_the_allowlist_is_recorded_as_not_called(
    client: TestClient, app: FastAPI, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    settings = make_settings(plugin_allowed_hosts=["another.test"])
    app.state.context = dataclasses.replace(app.state.context, settings=settings)

    suggestion = data(ask(client, inspection))["suggestion"]

    assert fake.seen == []
    assert (suggestion["status"], suggestion["error"], suggestion["duration_ms"]) == (
        "error",
        "address_not_allowed",
        0,
    )
    assert (suggestion["plugin_id"], suggestion["plugin_version"]) == ("text-to-finding", "0.1.0")


def test_a_plugin_whose_stored_manifest_no_longer_validates_is_not_called(
    client: TestClient, db: Session, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    plugin = db.get(Plugin, "text-to-finding")
    assert plugin is not None
    plugin.manifest = copy.deepcopy(plugin.manifest) | {"timeout_ms": 5}
    db.commit()

    suggestion = data(ask(client, inspection))["suggestion"]

    assert (suggestion["status"], suggestion["error"]) == ("error", "invalid_manifest")
    assert fake.seen == []


def test_a_request_too_large_for_the_plugin_is_recorded_and_not_sent(
    client: TestClient,
    plugin_hosts: FakePluginHosts,
    inspection: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = suggester(client, plugin_hosts)
    monkeypatch.setattr(suggestions, "MAX_REQUEST_BYTES", 1000)

    suggestion = data(ask(client, inspection))["suggestion"]

    assert fake.seen == []
    assert (suggestion["status"], suggestion["error"], suggestion["candidates"]) == (
        "error",
        "request_too_large",
        [],
    )
    assert events(client, inspection)[-1]["kind"] == "suggestion_recorded"


@pytest.mark.parametrize(
    "kind", [{"kind": "signal_provider", "signals": ["p_x"]}, {"kind": "connector"}]
)
def test_only_an_assistant_registers_the_capability(client: TestClient, kind: Any) -> None:
    refused = client.post("/v1/plugins", json=SUGGESTER | kind, headers=ADMIN)

    assert (refused.status_code, error(refused)["code"]) == (422, "invalid_request")


# --- who may ask -----------------------------------------------------------------------------


def test_only_the_owner_with_outcomes_record_in_their_office_may_ask(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)

    not_owner = ask(client, inspection, headers=OTHER_OFFICER)
    elsewhere = ask(client, inspection, headers=ELSEWHERE)
    auditor = ask(client, inspection, headers=AUDITOR)

    assert (not_owner.status_code, error(not_owner)["code"]) == (403, "not_owner")
    assert (elsewhere.status_code, error(elsewhere)["code"]) == (404, "not_found")
    assert (auditor.status_code, error(auditor)["code"]) == (403, "forbidden")
    assert fake.seen == []


def test_only_an_open_inspection_may_ask(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    paused = data(act(client, inspection, "pause"))
    report = signed(client, ready(client, data(act(client, paused, "resume"))))
    closed = data(client.get(f"/v1/inspections/{report['inspection_id']}", headers=OFFICER))

    while_paused = ask(client, paused)
    once_signed = ask(client, closed)

    assert error(while_paused)["code"] == "inspection_not_open"
    assert error(once_signed)["code"] == "inspection_not_open"
    assert fake.seen == []


@pytest.mark.parametrize(
    "body",
    [
        {"text": ""},
        {"text": "x" * 1001},
        {"text": "\u200b\u00a0"},
        {"text": "bad\u202etext"},
        {"locale": "english please"},
        {"locale": None},
        {"sentence": TEXT},
    ],
    ids=["empty", "too-long", "invisible", "bidi", "bad-locale", "no-locale", "unknown-field"],
)
def test_a_request_that_is_not_valid_is_refused_before_any_call(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any], body: Any
) -> None:
    fake = suggester(client, plugin_hosts)

    refused = ask(client, inspection, **body)

    assert (refused.status_code, error(refused)["code"]) == (422, "invalid_request")
    assert fake.seen == []


def test_the_longest_text_allowed_is_sent_as_written(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    fake = suggester(client, plugin_hosts)
    longest = "Carton manquant \u00e0 l'article 2. " * 32 + "x" * 8

    ask(client, inspection, longest, locale="fr-CH")

    (seen,) = fake.seen
    assert (len(longest), seen.body["text"], seen.body["locale"]) == (1000, longest, "fr-CH")


# --- using a candidate -----------------------------------------------------------------------


def _use(suggestion_id: str = "S1", candidate: int = 0, **finding: Any) -> dict[str, Any]:
    used = {"suggestion_id": suggestion_id, "candidate": candidate}
    return {
        "kind": "findings_added",
        "findings": [{"type": "VAL.001", "suggestion": used} | finding],
    }


def test_a_candidate_becomes_a_finding_only_when_the_officer_adds_it(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any]
) -> None:
    suggester(client, plugin_hosts)
    answered = data(ask(client, inspection))
    seen = inspection | {"sequence": answered["sequence"]}

    added = send(client, seen, _use(fields={"declared_value": "10000"}))

    (finding,) = data(added)["draft"]["findings"]
    assert finding["provenance"] == {
        "source": "text_to_finding",
        "suggestion_id": "S1",
        "candidate": 0,
    }
    assert (finding["decision"], finding["line_no"], finding["locked"]) == (
        "confirmed",
        1,
        ["line_no", "comment", "found_value"],
    )
    assert finding["fields"] == {"found_value": "15000", "comment": TEXT, "declared_value": "10000"}


@pytest.mark.parametrize(
    "event",
    [_use("S7"), _use(candidate=1), _use(type="QTY.003")],
    ids=["suggestion", "index", "type"],
)
def test_a_finding_cannot_name_a_candidate_the_inspection_does_not_hold(
    client: TestClient, plugin_hosts: FakePluginHosts, inspection: dict[str, Any], event: Any
) -> None:
    suggester(client, plugin_hosts)
    answered = data(ask(client, inspection))

    refused = send(client, inspection | {"sequence": answered["sequence"]}, event)

    assert (refused.status_code, error(refused)["code"]) == (422, "invalid_request")


def test_a_client_cannot_write_a_suggestion_as_an_event(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    forged = {"kind": "suggestion_recorded", "suggestion_id": "S1", "text": TEXT, "locale": "en"}

    refused = send(client, inspection, forged)

    assert (refused.status_code, error(refused)["code"]) == (422, "invalid_request")
