"""Signing freezes an inspection's inputs into one report row, in one transaction.

The inspection gets its last event, ``signed``; the report row holds the frozen inputs, their hash,
the report's hash and the platform's signature; the inspection moves to ``signed`` with
``closed_at``; and the audit log records ``inspection.signed`` with both hashes and the chain's
head.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.canonical import digest
from portorium.inspections.orm import Inspection, InspectionEvent
from portorium.reports.orm import InspectionReport
from tests.conftest import FakePluginHosts
from tests.inspections_support import (
    OFFICER,
    OTHER_OFFICER,
    act,
    decide,
    in_force,
    opened,
    send,
)
from tests.reports_support import ready, sign, signed, write
from tests.support import ADMIN, data, enabled_plugin, error


@pytest.fixture
def inspection(client: TestClient) -> dict[str, Any]:
    """An open inspection of a controlled declaration, with nothing done yet."""
    in_force(client)
    result: dict[str, Any] = opened(client, decide(client)["id"])
    return result


def test_signing_writes_the_report_closes_the_inspection_and_audits_both_hashes(
    client: TestClient, db: Session, inspection: dict[str, Any]
) -> None:
    prepared = ready(client, inspection)

    report = signed(client, prepared)

    row = db.get(InspectionReport, report["id"])
    closed = db.get(Inspection, inspection["id"])
    assert row is not None
    assert closed is not None
    last = (
        db.execute(
            select(InspectionEvent)
            .where(InspectionEvent.inspection_id == inspection["id"])
            .order_by(InspectionEvent.sequence.desc())
        )
        .scalars()
        .first()
    )
    assert last is not None
    assert (last.kind, last.payload) == ("signed", {"report_id": row.id, "revision": 1})
    assert (closed.status, closed.closed_at, closed.last_hash) == ("signed", last.at, last.hash)
    assert (row.last_sequence, row.last_hash) == (last.sequence, last.hash)
    assert row.frozen_inputs_sha256 == digest(row.frozen_inputs)
    assert (report["result"], report["revision"], report["supersedes"]) == ("compliant", 1, None)
    entry = db.execute(
        select(AuditEntry).where(AuditEntry.action == "inspection.signed")
    ).scalar_one()
    assert (entry.actor, entry.entity_type, entry.entity_id) == (
        "officer-flo",
        "inspection",
        inspection["id"],
    )
    assert {
        key: entry.details[key]
        for key in ("report_id", "report_sha256", "frozen_inputs_sha256", "last_hash")
    } == {
        "report_id": row.id,
        "report_sha256": row.report_sha256,
        "frozen_inputs_sha256": row.frozen_inputs_sha256,
        "last_hash": row.last_hash,
    }
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True


def test_the_signed_inspection_reads_as_signed_and_takes_no_more_events(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    report = signed(client, ready(client, inspection))

    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))
    written = send(client, read, {"kind": "time_note_added", "note": "Late."})
    again = sign(client, read)

    assert (read["status"], read["report_id"], read["closed_at"] is not None) == (
        "signed",
        report["id"],
        True,
    )
    assert written.status_code == 409
    assert error(written)["code"] == "inspection_not_open"
    assert error(again)["code"] == "inspection_not_open"


def test_signing_answers_the_report_in_the_official_language(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    prepared = ready(client, inspection)

    report = signed(client, prepared)

    (key,) = client.get("/.well-known/jwks.json").json()["keys"]
    assert (report["official"], report["rendering"]["language"]) == (True, "en")
    assert report["signature"]["key_id"] == key["kid"]
    assert report["report"]["header"]["officer"] == "officer-flo"
    assert report["report"]["chain"]["last_sequence"] == prepared["sequence"] + 1


FILLED = {"declared_value": "10000", "found_value": "15000"}


def _findings(*findings: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"kind": "findings_added", "findings": list(findings)}]


NOT_PERFORMED = {"result": "not_performed", "reason": "goods_unavailable", "note": "Gone."}
INCONCLUSIVE = {"result": "inconclusive", "reason": "analysis_inconclusive", "note": "No answer."}
BLOCKERS: dict[str, list[dict[str, Any]]] = {
    "finding_conflict": _findings(
        {"type": "VAL.001", "line_no": 1, "fields": FILLED},
        {"type": "VAL.002", "line_no": 1, "fields": FILLED},
    ),
    "field_missing": _findings({"type": "VAL.001", "line_no": 1, "fields": {"found_value": "1"}}),
    "line_unknown": _findings({"type": "VAL.001", "line_no": 9, "fields": FILLED}),
    "correction_unresolved": [
        {"kind": "correction_recorded", "path": "line.customs_value", "line_no": 1, "found": "1"}
    ],
    "reason_unanswered": [{"kind": "reason_checked", "reason": None, "answer": None}],
    "control_performed_missing": [{"kind": "details_updated", "control_performed": None}],
    "scope_invalid": [
        {"kind": "details_updated", "control_performed": "physical", "scope": "partial"},
        {"kind": "details_updated", "control_performed": "documentary"},
    ],
    "not_performed_with_evidence": [
        *_findings({"type": "VAL.001", "line_no": 1, "fields": FILLED}),
        {"kind": "outcome_declared", "outcome": NOT_PERFORMED},
    ],
    "inconclusive_with_infraction": [
        *_findings({"type": "VAL.001", "line_no": 1, "fields": FILLED}),
        {"kind": "outcome_declared", "outcome": INCONCLUSIVE},
    ],
}


@pytest.mark.parametrize("code", sorted(BLOCKERS))
def test_signing_is_refused_while_anything_blocks_it_and_changes_nothing(
    client: TestClient, db: Session, inspection: dict[str, Any], code: str
) -> None:
    prepared = ready(client, inspection)
    for event in BLOCKERS[code]:
        if event["kind"] == "reason_checked":
            event = event | {"reason": prepared["draft"]["reason_checks"][0]["reason"]}
        prepared = write(client, prepared, event)

    refused = sign(client, prepared)

    assert refused.status_code == 409
    assert error(refused)["code"] == "inspection_blocked"
    assert {problem["code"] for problem in error(refused)["details"]} == {code}
    assert db.execute(select(InspectionReport)).first() is None
    assert data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))["status"] == (
        "open"
    )


def test_only_the_owner_signs_an_open_inspection_they_have_seen_to_the_end(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    prepared = ready(client, inspection)

    by_another = sign(client, prepared, OTHER_OFFICER)
    stale = sign(client, prepared | {"sequence": prepared["sequence"] - 1})
    paused = data(act(client, prepared, "pause"))
    while_paused = sign(client, paused)

    assert (by_another.status_code, error(by_another)["code"]) == (403, "not_owner")
    assert error(stale)["code"] == "inspection_changed"
    assert error(while_paused)["code"] == "inspection_not_open"


def _not_checked(client: TestClient, inspection: dict[str, Any]) -> dict[str, Any]:
    """Every reason answered ``not_checked``, and no control performed."""
    for check in inspection["draft"]["reason_checks"]:
        answer = {"kind": "reason_checked", "reason": check["reason"], "answer": "not_checked"}
        inspection = write(client, inspection, answer)
    return write(client, inspection, {"kind": "details_updated", "control_performed": "none"})


@pytest.mark.parametrize(
    ("outcome", "result"),
    [(None, "irregularity"), (INCONCLUSIVE, "inconclusive"), (NOT_PERFORMED, "not_performed")],
    ids=["derived", "inconclusive", "not-performed"],
)
def test_the_result_is_derived_or_declared(
    client: TestClient, inspection: dict[str, Any], outcome: dict[str, Any] | None, result: str
) -> None:
    if outcome is None:
        prepared = ready(client, inspection)
        finding = {"type": "VAL.001", "line_no": 1, "fields": FILLED}
        prepared = write(client, prepared, {"kind": "findings_added", "findings": [finding]})
    else:
        prepared = _not_checked(client, inspection)
    prepared = write(client, prepared, {"kind": "outcome_declared", "outcome": outcome})

    report = signed(client, prepared)

    assert (report["result"], report["report"]["result"]["declared"]) == (
        result,
        outcome is not None,
    )


def test_not_performed_with_an_administrative_correction_and_confirmed_reasons_is_refused(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    """The reviewer's probe: evidence of an inspection on one declared not performed."""
    draft = ready(client, inspection)
    events: list[dict[str, Any]] = [
        {
            "kind": "correction_recorded",
            "path": "line.customs_value",
            "line_no": 1,
            "found": "2600",
        },
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "administrative",
            "justification": "Keyed wrongly.",
        },
        {"kind": "outcome_declared", "outcome": NOT_PERFORMED},
    ]
    for event in events:
        draft = write(client, draft, event)

    refused = sign(client, draft)

    assert refused.status_code == 409
    (problem,) = error(refused)["details"]
    reasons = [check["reason"] for check in draft["draft"]["reason_checks"]]
    assert (problem["code"], problem["about"]) == ("not_performed_with_evidence", ["C1", *reasons])


def test_a_signed_declaration_is_corrected_by_revision_not_by_a_new_inspection(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    report = signed(client, ready(client, inspection))

    again = client.post(
        f"/v1/decisions/{inspection['decision_id']}/inspection",
        json={"reason": "supervisor_instruction"},
        headers=OTHER_OFFICER,
    )
    waiting = data(client.get("/v1/inspections", headers=OFFICER))

    assert again.status_code == 409
    assert error(again) == {
        "code": "report_exists",
        "message": "This declaration's inspection is signed: revise its report to correct it.",
        "details": {"report_id": report["id"]},
    }
    assert waiting == []


def test_an_undecided_automatic_finding_blocks_signing_until_the_officer_decides(
    client: TestClient, plugin_hosts: FakePluginHosts
) -> None:
    in_force(client)
    enabled_plugin(client)
    proposed = {"type": "VAL.001", "line_no": 1, "prefill": FILLED, "rationale": "Low value."}
    answer = {
        "model_version": "xgb-7",
        "signals": [{"name": "p_fraud", "score": 0.1}],
        "proposed_findings": [proposed],
    }
    plugin_hosts.handlers["ml-scorer.test"] = lambda request: httpx.Response(200, json=answer)
    prepared = ready(client, opened(client, decide(client)["id"]))

    blocked = sign(client, prepared)
    rejected = {"kind": "proposal_rejected", "proposal_id": "P1", "reason": "Invoice matches."}
    report = signed(client, write(client, prepared, rejected))

    assert [p["code"] for p in error(blocked)["details"]] == ["proposal_undecided"]
    (contribution,) = report["report"]["ai_contributions"]
    assert (contribution["plugin_id"], contribution["rejected"]) == (
        "ml-scorer",
        [{"proposal": "P1", "type": "VAL.001", "reason": "Invoice matches."}],
    )
