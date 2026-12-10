"""A report signed after suggestions shows each text-to-finding plugin's contribution, verifies
from its frozen inputs, and its revision carries the suggestions on (P9)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi.testclient import TestClient

from portorium.reports.builder import REPORT_BUILDER_VERSION
from tests.conftest import FakePluginHosts
from tests.inspections_support import OFFICER, OTHER_OFFICER, decide, in_force, opened
from tests.reports_support import ready, revise, signed, write
from tests.suggest_support import ANSWER, HOST, FakeSuggester, ask, suggester
from tests.support import AUDITOR, data


def _slow(body: dict[str, Any]) -> httpx.Response:
    raise httpx.ReadTimeout("slow")


def _suggested(client: TestClient, plugin_hosts: FakePluginHosts) -> dict[str, Any]:
    """An inspection with two suggestions, the first used, the second a timeout."""
    in_force(client)
    inspection = opened(client, decide(client)["id"])
    fake = suggester(client, plugin_hosts)
    first = data(ask(client, inspection))
    fake.answer = _slow
    second = data(ask(client, inspection | {"sequence": first["sequence"]}))
    seen = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))
    assert seen["sequence"] == second["sequence"]
    used = {
        "type": "VAL.001",
        "suggestion": {"suggestion_id": "S1", "candidate": 0},
        "fields": {"declared_value": "10000"},
    }
    return write(client, seen, {"kind": "findings_added", "findings": [used]})


def test_the_report_counts_what_the_plugin_proposed_and_what_was_used(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    report = signed(client, ready(client, _suggested(client, plugin_hosts)))

    body = report["report"]
    assert body["report_builder_version"] == REPORT_BUILDER_VERSION == 2
    assert body["ai_contributions"] == [
        {
            "plugin_id": "text-to-finding",
            "capability": "text_to_findings",
            "plugin_versions": ["0.1.0"],
            "model_versions": ["heuristic-2"],
            "suggestions": 2,
            "failed": 1,
            "candidates_offered": 1,
            "candidates_used": 1,
            "fallback_reasons": {"no_model_configured": 1},
        }
    ]
    (finding,) = body["findings"]
    assert finding["provenance"] == {
        "source": "text_to_finding",
        "suggestion_id": "S1",
        "candidate": 0,
    }
    verified = client.post(f"/v1/reports/{report['id']}/verify", headers=AUDITOR)
    assert data(verified)["status"] == "reproduced"


def test_a_revision_keeps_the_suggestions_and_numbers_the_next_one_after_them(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    report = signed(client, ready(client, _suggested(client, plugin_hosts)))
    fake = plugin_hosts.handlers[HOST]
    assert isinstance(fake, FakeSuggester)
    fake.answer = lambda body: httpx.Response(200, json=ANSWER)

    revision = data(revise(client, report, OTHER_OFFICER))
    third = data(ask(client, revision, headers=OTHER_OFFICER))

    assert [s["id"] for s in revision["draft"]["suggestions"]] == ["S1", "S2"]
    assert third["suggestion"]["id"] == "S3"


def test_a_report_with_a_finding_from_a_suggestion_is_listed_with_its_signal(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    signal = {"category": "document_fraud", "note": "Same printer as in May."}
    draft = _suggested(client, plugin_hosts)
    draft = write(client, draft, {"kind": "details_updated", "intelligence": signal})
    report = signed(client, ready(client, draft))

    listed = data(client.get("/v1/intelligence", headers=AUDITOR))

    assert [(item["report_id"], item["category"]) for item in listed] == [
        (report["id"], "document_fraud")
    ]
