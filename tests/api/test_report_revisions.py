"""A correction after signing is a revision: a new draft seeded from the last report, signed into
report revision n + 1, which supersedes revision n. Both are kept."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from tests.inspections_support import ANYWHERE, ELSEWHERE, OFFICER, OTHER_OFFICER
from tests.reports_support import first_report, ready, revise, signed, write
from tests.support import AUDITOR, data, error

FINDING = {
    "type": "VAL.001",
    "line_no": 1,
    "fields": {"declared_value": "10000", "found_value": "15000"},
}


@pytest.fixture
def report(client: TestClient) -> dict[str, Any]:
    """A signed report with one finding, by ``officer-flo``."""
    first = first_report(client)
    draft = data(revise(client, first))
    with_finding = write(client, draft, {"kind": "findings_added", "findings": [FINDING]})
    return signed(client, with_finding)


def _opened(client: TestClient, report: dict[str, Any], headers: dict[str, str]) -> Any:
    response = revise(client, report, headers)
    assert response.status_code == 201, response.text
    return data(response)


def test_a_revision_is_a_new_draft_seeded_from_the_report_it_corrects(
    client: TestClient, report: dict[str, Any]
) -> None:
    draft = _opened(client, report, OTHER_OFFICER)

    frozen = report["report"]
    assert (draft["status"], draft["owner"], draft["revision"]) == ("open", "officer-gus", 3)
    assert draft["revises"] == {
        "report_id": report["id"],
        "report_sha256": report["report_sha256"],
        "reason": "The laboratory result arrived.",
    }
    assert [f["id"] for f in draft["draft"]["findings"]] == [f["id"] for f in frozen["findings"]]
    assert {c["reason"]: c["answer"] for c in draft["draft"]["reason_checks"]} == frozen[
        "reason_checks"
    ]
    assert draft["draft"]["details"]["control_performed"] == "documentary"
    assert (draft["declaration_version"], draft["decision_id"]) == (
        frozen["header"]["declaration_version"],
        frozen["header"]["decision_id"],
    )
    assert draft["blockers"] == []


def test_signing_a_revision_supersedes_the_last_report_and_both_are_kept(
    client: TestClient, report: dict[str, Any]
) -> None:
    draft = _opened(client, report, OTHER_OFFICER)
    fixed = write(client, draft, {"kind": "finding_removed", "finding_id": "F1"}, OTHER_OFFICER)

    revised = signed(client, fixed, OTHER_OFFICER)
    listed = data(
        client.get("/v1/reports", params={"declaration_id": "D-2026-000001"}, headers=AUDITOR)
    )
    previous = data(client.get(f"/v1/reports/{report['id']}", headers=AUDITOR))

    assert (revised["revision"], revised["supersedes"], revised["result"]) == (
        3,
        report["id"],
        "compliant",
    )
    assert revised["report"]["supersedes"]["report_sha256"] == report["report_sha256"]
    assert [(r["revision"], r["result"], r["superseded_by"]) for r in listed] == [
        (1, "compliant", report["id"]),
        (2, "irregularity", revised["id"]),
        (3, "compliant", None),
    ]
    assert (previous["superseded_by"], previous["result"]) == (revised["id"], "irregularity")
    for one in listed:
        verified = client.post(f"/v1/reports/{one['id']}/verify", headers=AUDITOR)
        assert data(verified)["status"] == "reproduced"


def test_a_revision_continues_the_numbering_of_findings(
    client: TestClient, report: dict[str, Any]
) -> None:
    draft = _opened(client, report, OFFICER)

    added = write(client, draft, {"kind": "findings_added", "findings": [FINDING | {"line_no": 2}]})

    assert [finding["id"] for finding in added["draft"]["findings"]] == ["F1", "F2"]


def test_only_the_latest_revision_can_be_revised(
    client: TestClient, report: dict[str, Any]
) -> None:
    refused = revise(client, {"id": report["supersedes"]})

    assert refused.status_code == 409
    assert error(refused)["code"] == "report_superseded"
    assert error(refused)["details"] == {"report_id": report["id"]}


def test_a_declaration_has_one_draft_at_a_time(client: TestClient, report: dict[str, Any]) -> None:
    draft = _opened(client, report, OFFICER)

    second = revise(client, report, OTHER_OFFICER)

    assert second.status_code == 409
    assert error(second) == {
        "code": "inspection_exists",
        "message": "This declaration already has an inspection being drafted.",
        "details": {"inspection_id": draft["id"]},
    }


def test_revising_is_limited_to_the_office_of_the_report(
    client: TestClient, report: dict[str, Any]
) -> None:
    elsewhere = revise(client, report, ELSEWHERE)
    anywhere = revise(client, report, ANYWHERE)

    assert (elsewhere.status_code, error(elsewhere)["code"]) == (404, "not_found")
    assert anywhere.status_code == 201


def test_opening_a_revision_is_audited_with_the_report_it_corrects(
    client: TestClient, db: Session, report: dict[str, Any]
) -> None:
    draft = _opened(client, report, OTHER_OFFICER)

    entry = (
        db.execute(
            select(AuditEntry)
            .where(AuditEntry.action == "inspection.revision_opened")
            .order_by(AuditEntry.seq.desc())
        )
        .scalars()
        .first()
    )

    assert entry is not None
    assert (entry.actor, entry.entity_id) == ("officer-gus", draft["id"])
    assert {
        key: entry.details[key] for key in ("revision", "revises", "report_sha256", "reason")
    } == {
        "revision": 3,
        "revises": report["id"],
        "report_sha256": report["report_sha256"],
        "reason": "The laboratory result arrived.",
    }
    assert entry.details["event_sha256"] == draft["hash"]


def test_a_revision_draft_reads_like_any_inspection_and_its_first_event_is_the_revision(
    client: TestClient, report: dict[str, Any]
) -> None:
    draft = _opened(client, report, OFFICER)

    events = data(client.get(f"/v1/inspections/{draft['id']}/events", headers=OFFICER))
    read = data(client.get(f"/v1/inspections/{draft['id']}", headers=OFFICER))

    assert [event["kind"] for event in events] == ["opened_as_revision"]
    assert read["sequence"] == 1
    assert ready(client, read)["blockers"] == []
