"""Record signed reports, so later releases can prove they still build them the same way.

Run once per report builder version, before the builder changes again:

    uv run python -m tests.golden.capture_reports

It drives the API through representative inspections (nothing found; an irregularity with every
source of finding, an administrative correction, documents, a signal and AI contributions; a
declared inconclusive result; a revision) and writes, under ``tests/golden/reports/``, each
report's frozen inputs, its report JSON, its hash and its signature, with the taxonomy, the
settings and the public key they need. An existing file is never overwritten.
``tests/unit/test_golden_reports.py`` builds every report again and checks it on every run.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from portorium.reports.builder import REPORT_BUILDER_VERSION
from portorium.reports.orm import InspectionReport
from tests.conftest import FakePluginHosts, build_app
from tests.factories import declaration_payload, document, line, settings_payload, taxonomy_payload
from tests.inspections_support import OTHER_OFFICER, in_force, opened
from tests.reports_support import ready, revise, signed, write
from tests.support import AUDITOR, INTEGRATOR, data, enabled_plugin, make_settings

REPORTS_DIR = Path(__file__).parent / "reports"
DOCUMENTS = "documents.json"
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
Scenario = Callable[[TestClient], dict[str, Any]]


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


def _nothing_found(client: TestClient) -> dict[str, Any]:
    return signed(client, ready(client, opened(client, _decide(client, "D-GOLD-1")["id"])))


def _irregularity(client: TestClient) -> dict[str, Any]:
    draft = ready(client, opened(client, _decide(client, "D-GOLD-2")["id"]))
    events: list[dict[str, Any]] = [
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
            "observations": "Invoice amended by hand.",
            "intelligence": {"category": "document_fraud", "note": "Same handwriting as May."},
        },
        {"kind": "time_note_added", "note": "Waited for the broker."},
    ]
    for event in events:
        draft = write(client, draft, event)
    return signed(client, draft)


def _inconclusive(client: TestClient) -> dict[str, Any]:
    draft = ready(client, opened(client, _decide(client, "D-GOLD-3")["id"]))
    finding = {"type": "QTY.003", "line_no": 2, "fields": {"quantity": "12", "unit": "kg"}}
    outcome = {"result": "inconclusive", "reason": "analysis_inconclusive", "note": "No answer."}
    draft = write(client, draft, {"kind": "findings_added", "findings": [finding]})
    draft = write(client, draft, {"kind": "outcome_declared", "outcome": outcome})
    return signed(client, draft)


def _revision(client: TestClient, first: dict[str, Any]) -> dict[str, Any]:
    response = revise(client, first, OTHER_OFFICER, "The laboratory found undeclared goods.")
    assert response.status_code == 201, response.text
    finding = {"type": "QTY.003", "line_no": 2, "fields": {"quantity": "3", "unit": "pcs"}}
    draft = write(
        client, data(response), {"kind": "findings_added", "findings": [finding]}, OTHER_OFFICER
    )
    return signed(client, draft, OTHER_OFFICER)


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
    return {
        "scenario": scenario,
        "report_id": report["id"],
        "frozen_inputs": frozen,
        "report": report["report"],
        "report_sha256": report["report_sha256"],
        "signature": {"jws": report["signature"]["jws"], "key_id": report["signature"]["key_id"]},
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


def capture() -> dict[str, dict[str, Any]]:
    hosts = FakePluginHosts()
    hosts.handlers["ml-scorer.test"] = _answer
    app = build_app(make_settings(), httpx.Client(transport=httpx.MockTransport(hosts)))
    with TestClient(app) as client:
        in_force(client)
        enabled_plugin(client)
        first = _nothing_found(client)
        reports = {
            "nothing-found": first,
            "irregularity": _irregularity(client),
            "inconclusive": _inconclusive(client),
            "revision": _revision(client, first),
        }
        files = {f"{name}.json": _fixture(app, client, name, one) for name, one in reports.items()}
        files[DOCUMENTS] = {
            "report_builder_version": REPORT_BUILDER_VERSION,
            "taxonomy": taxonomy_payload(),
            "settings": settings_payload(),
            "jwks": client.get("/.well-known/jwks.json").json(),
        }
    return files


def main() -> int:
    files = capture()
    existing = [name for name in files if (REPORTS_DIR / name).exists()]
    if existing:
        sys.stderr.write(f"{', '.join(existing)} already exist; fixtures are never overwritten.\n")
        return 1
    REPORTS_DIR.mkdir(exist_ok=True)
    for name, content in files.items():
        text = json.dumps(content, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
        (REPORTS_DIR / name).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
