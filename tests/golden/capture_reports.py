"""Record signed reports, so later releases can prove they still build and word them the same way.

Run once per report builder or renderer version, before either changes again:

    uv run python -m tests.golden.capture_reports

It drives the API through representative inspections (nothing found; an irregularity with every
source of finding, an administrative correction, documents, a signal, AI contributions and
officer text outside ASCII; a declared inconclusive result; an inspection not performed; a
revision) and writes, under ``tests/golden/reports/``, each report's frozen inputs, its report
JSON, its hash, its signature and its renderings (official, and a French courtesy translation),
with the taxonomy and settings as stored and the published report keys they need. Reports of
builder 1 and renderer 1 are at the root of that folder, as they were first captured; each later
pair of versions has a folder of its own (``capture_dir``). An existing file is never
overwritten. ``tests/unit/test_golden_reports.py`` checks every set on every run.

From builder 2, the irregularity also has a finding drafted from a text-to-finding suggestion,
and a suggestion whose call failed.
"""

from __future__ import annotations

import itertools
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from portorium.configuration.orm import SettingsVersion
from portorium.outcomes.taxonomy_orm import TaxonomyVersion
from portorium.reports.builder import REPORT_BUILDER_VERSION
from portorium.reports.orm import InspectionReport
from portorium.reports.render import RENDERER_VERSION
from tests.conftest import FakePluginHosts, build_app
from tests.factories import (
    category,
    declaration_payload,
    document,
    finding_field,
    finding_type,
    line,
    taxonomy_payload,
    text,
)
from tests.inspections_support import (
    OFFICER,
    OTHER_OFFICER,
    active_settings,
    active_taxonomy,
    opened,
)
from tests.reports_support import ready, revise, signed, write
from tests.support import (
    AUDITOR,
    INTEGRATOR,
    active_policy,
    active_rule,
    data,
    enabled_plugin,
    make_settings,
)

REPORTS_DIR = Path(__file__).parent / "reports"
DOCUMENTS = "documents.json"
SUGGESTER = {
    "id": "text-to-finding",
    "kind": "assistant",
    "signals": [],
    "base_url": "http://text-to-finding.test",
    "capabilities": ["text_to_findings"],
    "version": "0.1.0",
}
SUGGESTED = {
    "contract_version": "1",
    "source": "heuristic",
    "model_version": "heuristic-2",
    "fallback_reason": "busy",
    "candidates": [
        {
            "type": "QTY.003",
            "confidence": 0.86,
            "matched_terms": ["cartons cach\u00e9s"],
            "prefill": {"quantity": 12, "unit": "pcs"},
            "line_no": 2,
        },
        {"type": "VAL.002", "confidence": 0.31, "matched_terms": [], "prefill": {}},
        {"type": "XYZ.999", "confidence": 0.3},
    ],
}
SUGGESTION_TEXT = "Douze cartons cach\u00e9s derri\u00e8re la ligne 2."
PROPOSALS = [
    {
        "type": "VAL.001",
        "line_no": 1,
        "prefill": {"declared_value": "10000", "found_value": "14800"},
        "confidence": 0.81,
        "rationale": "Value per kilogram far below comparable imports.",
    },
    {"type": "QTY.003", "line_no": 2, "prefill": {"quantity": "40"}, "confidence": 0.4},
    {"type": "XYZ.999", "prefill": {}},
]
UNCOOPERATIVE = finding_type(
    "BEH.001",
    label=text("Uncooperative declarant", "D\u00e9clarant peu coop\u00e9ratif"),
    description=text(
        "The declarant hindered the control.",
        "Le d\u00e9clarant a g\u00ean\u00e9 le contr\u00f4le.",
    ),
    infraction=False,
    severity="medium",
    fields=[finding_field()],
    summary=text(
        "Declarant uncooperative: {comment}", "D\u00e9clarant peu coop\u00e9ratif : {comment}"
    ),
    keywords={},
    correctable_from=[],
    wco_ref=None,
)
"""A finding that is not an infraction, which an inconclusive result may keep."""
OBSERVATIONS = (
    "Facture corrig\u00e9e \u00e0 la main \u2014 \u00ab\u00a0r\u00e9vis\u00e9e\u00a0\u00bb."
)
TIME_NOTE = "Waited for the broker \U0001f69a (40 min)."
"""Officer text outside ASCII, one character outside the Basic Multilingual Plane among it."""


def _in_force(client: TestClient) -> None:
    active_policy(client)
    active_rule(client)
    base = taxonomy_payload()
    active_taxonomy(
        client,
        categories=[*base["categories"], category("BEH")],
        types=[*base["types"], UNCOOPERATIVE],
    )
    active_settings(client)
    enabled_plugin(client)
    if REPORT_BUILDER_VERSION >= 2:
        enabled_plugin(client, **SUGGESTER)


def _decide(client: TestClient, declaration_id: str) -> dict[str, Any]:
    payload = declaration_payload(
        declaration_id=declaration_id,
        line_items=[line(1), line(2)],
        documents=[document(), document(kind="packing_list", number="PL-77")],
    )
    response = client.post("/v1/decisions", json=payload, headers=INTEGRATOR)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = data(response)
    return result


def _inspection(client: TestClient, declaration_id: str) -> dict[str, Any]:
    inspection: dict[str, Any] = opened(client, _decide(client, declaration_id)["id"])
    return inspection


def _sent(
    client: TestClient, draft: dict[str, Any], events: list[dict[str, Any]]
) -> dict[str, Any]:
    for event in events:
        draft = write(client, draft, event)
    return signed(client, draft)


def _suggested(client: TestClient, draft: dict[str, Any]) -> dict[str, Any]:
    """Two suggestions, the first answered and its first candidate used, the second failed."""
    for _ in range(2):
        body = {"expected_sequence": draft["sequence"], "text": SUGGESTION_TEXT, "locale": "fr"}
        response = client.post(f"/v1/inspections/{draft['id']}/suggest", json=body, headers=OFFICER)
        assert response.status_code == 200, response.text
        draft = draft | {"sequence": data(response)["sequence"]}
    used = {"type": "QTY.003", "suggestion": {"suggestion_id": "S1", "candidate": 0}}
    return write(client, draft, {"kind": "findings_added", "findings": [used]})


def _irregularity(client: TestClient) -> dict[str, Any]:
    draft = ready(client, _inspection(client, "D-GOLD-2"))
    if REPORT_BUILDER_VERSION >= 2:
        draft = _suggested(client, draft)
    return _sent(
        client,
        draft,
        [
            {"kind": "proposal_confirmed", "proposal_id": "P1", "fields": {"comment": "Agreed."}},
            {"kind": "proposal_rejected", "proposal_id": "P2", "reason": "Forty pieces declared."},
            {
                "kind": "correction_recorded",
                "path": "line.customs_value",
                "line_no": 2,
                "found": "2600",
            },
            {
                "kind": "correction_resolved",
                "correction_id": "C1",
                "resolution": "administrative",
                "justification": "Freight was keyed into the value by the broker.",
            },
            {"kind": "checklist_ticked", "item": "invoice", "ticked": True},
            {
                "kind": "details_updated",
                "documents_checked": [0, 1],
                "observations": OBSERVATIONS,
                "intelligence": {"category": "document_fraud", "note": "Same handwriting as May."},
            },
            {"kind": "time_note_added", "note": TIME_NOTE},
        ],
    )


def _inconclusive(client: TestClient) -> dict[str, Any]:
    finding = {"type": "BEH.001", "fields": {"comment": "Refused to open the container."}}
    outcome = {"result": "inconclusive", "reason": "analysis_inconclusive", "note": "No answer."}
    return _sent(
        client,
        ready(client, _inspection(client, "D-GOLD-3")),
        [
            {"kind": "findings_added", "findings": [finding]},
            {"kind": "outcome_declared", "outcome": outcome},
        ],
    )


def _not_performed(client: TestClient) -> dict[str, Any]:
    draft = _inspection(client, "D-GOLD-4")
    outcome = {"result": "not_performed", "reason": "goods_unavailable", "note": "Container left."}
    answers = [
        {"kind": "reason_checked", "reason": check["reason"], "answer": "not_checked"}
        for check in draft["draft"]["reason_checks"]
    ]
    return _sent(
        client,
        draft,
        [
            *answers,
            {"kind": "details_updated", "control_performed": "none"},
            {"kind": "outcome_declared", "outcome": outcome},
        ],
    )


def _revision(client: TestClient, first: dict[str, Any]) -> dict[str, Any]:
    response = revise(client, first, OTHER_OFFICER, "The laboratory found undeclared goods.")
    assert response.status_code == 201, response.text
    finding = {"type": "QTY.003", "line_no": 2, "fields": {"quantity": "3", "unit": "pcs"}}
    added = {"kind": "findings_added", "findings": [finding]}
    return signed(client, write(client, data(response), added, OTHER_OFFICER), OTHER_OFFICER)


def _fixture(
    app: FastAPI, client: TestClient, scenario: str, report: dict[str, Any]
) -> dict[str, Any]:
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as session:
        row = session.get(InspectionReport, report["id"])
        assert row is not None
        frozen = row.frozen_inputs
    verified = client.post(f"/v1/reports/{report['id']}/verify", headers=AUDITOR)
    assert data(verified)["status"] == "reproduced", verified.text
    french = data(client.get(f"/v1/reports/{report['id']}", params={"lang": "fr"}, headers=AUDITOR))
    return {
        "scenario": scenario,
        "report_id": report["id"],
        "frozen_inputs": frozen,
        "report": report["report"],
        "report_sha256": report["report_sha256"],
        "signature": {"jws": report["signature"]["jws"], "key_id": report["signature"]["key_id"]},
        "renderings": {"en": report["rendering"], "fr": french["rendering"]},
    }


def _documents(app: FastAPI, client: TestClient) -> dict[str, Any]:
    factory: sessionmaker[Session] = app.state.session_factory
    with factory() as session:
        taxonomy, settings = session.get(TaxonomyVersion, 1), session.get(SettingsVersion, 1)
        assert taxonomy is not None
        assert settings is not None
        stored = {"taxonomy": taxonomy.document, "settings": settings.document}
    return stored | {
        "report_builder_version": REPORT_BUILDER_VERSION,
        "renderer_version": RENDERER_VERSION,
        "report_keys": client.get("/.well-known/report-keys.json").json(),
    }


def _answer(request: httpx.Request) -> httpx.Response:
    """A signal provider that proposes findings on the irregularity scenario's declaration."""
    proposed = PROPOSALS if b"D-GOLD-2" in request.content else []
    answer = {
        "model_version": "xgb-7",
        "signals": [{"name": "p_fraud", "score": 0.2}],
        "proposed_findings": proposed,
    }
    return httpx.Response(200, json=answer)


def _suggester() -> Callable[[httpx.Request], httpx.Response]:
    """The text-to-finding plugin: it answers the first request, then fails."""
    calls = itertools.count()

    def answer(request: httpx.Request) -> httpx.Response:
        if next(calls):
            return httpx.Response(503)
        return httpx.Response(200, json=SUGGESTED)

    return answer


def capture_dir(builder: int = REPORT_BUILDER_VERSION, renderer: int = RENDERER_VERSION) -> Path:
    """Where the reports of these builder and renderer versions are kept."""
    if (builder, renderer) == (1, 1):
        return REPORTS_DIR
    return REPORTS_DIR / f"builder-{builder}-renderer-{renderer}"


def capture() -> dict[str, dict[str, Any]]:
    hosts = FakePluginHosts()
    hosts.handlers["ml-scorer.test"] = _answer
    hosts.handlers["text-to-finding.test"] = _suggester()
    app = build_app(make_settings(), httpx.Client(transport=httpx.MockTransport(hosts)))
    with TestClient(app) as client:
        _in_force(client)
        first = signed(client, ready(client, _inspection(client, "D-GOLD-1")))
        reports = {
            "nothing-found": first,
            "irregularity": _irregularity(client),
            "inconclusive": _inconclusive(client),
            "not-performed": _not_performed(client),
            "revision": _revision(client, first),
        }
        files = {f"{name}.json": _fixture(app, client, name, one) for name, one in reports.items()}
        files[DOCUMENTS] = _documents(app, client)
    return files


def main() -> int:
    files = capture()
    target = capture_dir()
    existing = [name for name in files if (target / name).exists()]
    if existing:
        sys.stderr.write(f"{', '.join(existing)} already exist; fixtures are never overwritten.\n")
        return 1
    target.mkdir(exist_ok=True)
    for name, content in files.items():
        written = json.dumps(content, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
        (target / name).write_text(written, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
