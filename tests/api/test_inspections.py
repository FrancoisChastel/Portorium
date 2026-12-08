"""Opening, reading and writing an inspection through the API."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.inspections.orm import InspectionEvent
from tests.inspections_support import (
    ANYWHERE,
    ELSEWHERE,
    OFFICER,
    OTHER_OFFICER,
    act,
    active_settings,
    active_taxonomy,
    decide,
    in_force,
    opened,
    send,
)
from tests.support import ADMIN, AUDITOR, active_policy, data, error, tampering

CORRECTION = {"kind": "correction_recorded", "path": "line.customs_value", "line_no": 1}


@pytest.fixture
def decision(client: TestClient) -> dict[str, Any]:
    in_force(client)
    return decide(client)


@pytest.fixture
def inspection(client: TestClient, decision: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = opened(client, decision["id"])
    return result


def _audited(db: Session) -> list[tuple[str, str]]:
    entries = db.execute(
        select(AuditEntry).where(AuditEntry.entity_type == "inspection").order_by(AuditEntry.seq)
    ).scalars()
    return [(entry.action, entry.actor) for entry in entries]


def test_an_officer_opens_an_inspection_on_a_decision(
    client: TestClient, decision: dict[str, Any], db: Session
) -> None:
    response = client.post(f"/v1/decisions/{decision['id']}/inspection", headers=OFFICER)

    assert response.status_code == 201, response.text
    inspection = data(response)
    assert (inspection["status"], inspection["owner"], inspection["sequence"]) == (
        "open",
        "officer-flo",
        1,
    )
    assert (inspection["decision_id"], inspection["office"]) == (decision["id"], "NBO")
    assert (inspection["taxonomy_version"], inspection["settings_version"]) == (1, 1)
    assert inspection["decision"]["control_type"] == "documentary"
    assert [check["answer"] for check in inspection["draft"]["reason_checks"]] == [None]
    assert inspection["draft"]["checklist"] == [{"item": "invoice", "ticked": False}]
    assert {problem["code"] for problem in inspection["blockers"]} == {
        "reason_unanswered",
        "control_performed_missing",
    }
    assert _audited(db) == [("inspection.opened", "officer-flo")]


def test_reading_an_inspection_gives_its_state_problems_and_sequence(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=AUDITOR))

    assert {key: read[key] for key in ("id", "sequence", "hash", "draft", "problems")} == {
        key: inspection[key] for key in ("id", "sequence", "hash", "draft", "problems")
    }


def test_a_decision_has_one_inspection_being_drafted(
    client: TestClient, decision: dict[str, Any], inspection: dict[str, Any]
) -> None:
    again = client.post(f"/v1/decisions/{decision['id']}/inspection", headers=OTHER_OFFICER)

    assert again.status_code == 409
    assert error(again)["code"] == "inspection_exists"
    assert error(again)["details"] == {"inspection_id": inspection["id"]}


@pytest.mark.parametrize(
    ("missing", "code"),
    [("taxonomy", "no_active_taxonomy"), ("settings", "no_active_settings")],
)
def test_an_inspection_needs_a_taxonomy_and_settings_in_force(
    client: TestClient, missing: str, code: str
) -> None:
    from tests.support import active_rule

    active_policy(client)
    active_rule(client)
    if missing != "taxonomy":
        active_taxonomy(client)
    if missing != "settings":
        active_settings(client)
    decision = decide(client)

    response = client.post(f"/v1/decisions/{decision['id']}/inspection", headers=OFFICER)

    assert (response.status_code, error(response)["code"]) == (409, code)


def test_an_unknown_decision_or_inspection_is_not_found(client: TestClient) -> None:
    in_force(client)

    assert client.post("/v1/decisions/nope/inspection", headers=OFFICER).status_code == 404
    assert client.get("/v1/inspections/nope", headers=OFFICER).status_code == 404
    assert client.get("/v1/inspections/nope/events", headers=OFFICER).status_code == 404


def test_writing_appends_an_event_and_answers_with_the_new_state(
    client: TestClient, inspection: dict[str, Any], db: Session
) -> None:
    written = send(client, inspection, CORRECTION | {"found": "15000"})

    assert written.status_code == 200, written.text
    after = data(written)
    assert after["sequence"] == 2
    (correction,) = after["draft"]["corrections"]
    assert (correction["declared"], correction["candidates"][0]["type"]) == ("10000", "VAL.001")
    assert "correction_unresolved" in {problem["code"] for problem in after["blockers"]}
    assert _audited(db) == [("inspection.opened", "officer-flo")]


def test_a_write_from_a_stale_tab_is_refused_with_the_current_sequence(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    """Two tabs read the inspection at sequence 1; the first write wins, the second must
    reload."""
    first_tab, second_tab = dict(inspection), dict(inspection)
    assert (
        send(client, first_tab, {"kind": "time_note_added", "note": "Tab one"}).status_code == 200
    )

    stale = send(client, second_tab, {"kind": "time_note_added", "note": "Tab two"})

    assert stale.status_code == 409
    assert (error(stale)["code"], error(stale)["details"]) == (
        "inspection_changed",
        {"current_sequence": 2},
    )
    notes = data(client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER))["draft"]
    assert [note["note"] for note in notes["time_notes"]] == ["Tab one"]


def test_an_invalid_event_is_refused_and_nothing_is_stored(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    refused = send(client, inspection, CORRECTION | {"found": "10000"})
    unknown = send(client, inspection, {"kind": "opened"})

    assert (refused.status_code, error(refused)["code"]) == (422, "invalid_request")
    assert unknown.status_code == 422
    events = data(client.get(f"/v1/inspections/{inspection['id']}/events", headers=OFFICER))
    assert [event["kind"] for event in events] == ["opened"]


def test_pausing_resuming_and_pending_are_server_timed(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    paused = data(act(client, inspection, "pause"))
    refused = send(client, paused, {"kind": "time_note_added", "note": "Paused?"})
    resumed = data(act(client, paused, "resume"))
    pending = data(
        act(
            client,
            resumed,
            "pending",
            reason="laboratory_analysis",
            expected_on="2026-12-20",
            note="Sample LAB-1 sent.",
        )
    )
    back = data(act(client, pending, "resume"))

    assert (paused["status"], resumed["status"], pending["status"], back["status"]) == (
        "paused",
        "open",
        "pending_external",
        "open",
    )
    assert (refused.status_code, error(refused)["code"]) == (409, "inspection_not_open")
    assert pending["draft"]["pending"]["expected_on"] == "2026-12-20"
    events = data(client.get(f"/v1/inspections/{inspection['id']}/events", headers=OFFICER))
    assert [event["kind"] for event in events] == [
        "opened",
        "paused",
        "resumed",
        "pending_entered",
        "pending_left",
    ]


def test_an_other_reason_for_waiting_needs_a_note(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    response = act(client, inspection, "pending", reason="other", expected_on="2026-12-20")

    assert response.status_code == 422


def test_only_the_owner_writes_and_another_officer_takes_over_with_a_reason(
    client: TestClient, inspection: dict[str, Any], db: Session
) -> None:
    refused = send(client, inspection, {"kind": "time_note_added", "note": "Mine"}, OTHER_OFFICER)
    taken = act(client, inspection, "take-over", OTHER_OFFICER, reason="Flo went home ill.")

    assert (refused.status_code, error(refused)["code"]) == (403, "not_owner")
    assert taken.status_code == 200, taken.text
    after = data(taken)
    assert after["owner"] == "officer-gus"
    locked_out = send(client, after, {"kind": "time_note_added", "note": "Mine"})
    assert (locked_out.status_code, error(locked_out)["code"]) == (403, "not_owner")
    assert send(client, after, {"kind": "time_note_added", "note": "Ok"}, OTHER_OFFICER).is_success
    assert _audited(db) == [
        ("inspection.opened", "officer-flo"),
        ("inspection.taken_over", "officer-gus"),
    ]
    entry = db.execute(
        select(AuditEntry).where(AuditEntry.action == "inspection.taken_over")
    ).scalar_one()
    assert (entry.details["previous_owner"], entry.details["reason"]) == (
        "officer-flo",
        "Flo went home ill.",
    )
    assert entry.details["event_sha256"] == after["hash"]


def test_taking_over_needs_a_reason_and_is_refused_to_the_owner(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    silent = act(client, inspection, "take-over", OTHER_OFFICER, reason=" ")
    own = act(client, inspection, "take-over", reason="Taking my own.")

    assert silent.status_code == 422
    assert (own.status_code, error(own)["code"]) == (422, "invalid_request")


def test_office_scoping_applies_to_opening_taking_over_and_writing(
    client: TestClient, decision: dict[str, Any]
) -> None:
    outside = client.post(f"/v1/decisions/{decision['id']}/inspection", headers=ELSEWHERE)
    inspection = opened(client, decision["id"], ANYWHERE)
    take_over = act(client, inspection, "take-over", ELSEWHERE, reason="I am closer to it.")
    taken = act(client, inspection, "take-over", OFFICER, reason="I am at NBO today.")

    assert (outside.status_code, error(outside)["code"]) == (403, "outside_office")
    assert (take_over.status_code, error(take_over)["code"]) == (403, "outside_office")
    assert taken.status_code == 200
    assert data(client.get(f"/v1/inspections/{inspection['id']}", headers=ELSEWHERE))["id"]


def test_the_events_route_returns_the_chain_and_says_whether_it_verifies(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    send(client, inspection, {"kind": "time_note_added", "note": "Started."})

    response = client.get(f"/v1/inspections/{inspection['id']}/events", headers=OFFICER)

    events = data(response)
    assert [(event["sequence"], event["kind"], event["actor"]) for event in events] == [
        (1, "opened", "officer-flo"),
        (2, "time_note_added", "officer-flo"),
    ]
    assert events[1]["previous_hash"] == events[0]["hash"]
    assert response.json()["meta"] == {"valid": True, "first_invalid_sequence": None}


def test_a_tampered_chain_makes_the_inspection_unreadable_and_unwritable(
    client: TestClient, inspection: dict[str, Any], db: Session
) -> None:
    send(client, inspection, {"kind": "time_note_added", "note": "Original."})
    with tampering(db):
        db.execute(
            update(InspectionEvent)
            .where(InspectionEvent.sequence == 2)
            .values(payload={"note": "Rewritten."})
        )

    read = client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER)
    written = send(client, inspection, {"kind": "time_note_added", "note": "x"}, sequence=2)
    events = client.get(f"/v1/inspections/{inspection['id']}/events", headers=OFFICER)

    assert (read.status_code, error(read)["code"]) == (409, "inspection_unreadable")
    assert (written.status_code, error(written)["code"]) == (409, "inspection_unreadable")
    assert events.json()["meta"] == {"valid": False, "first_invalid_sequence": 2}
    assert "Rewritten" not in read.text


def test_a_head_that_disagrees_with_its_events_makes_the_inspection_unreadable(
    client: TestClient, inspection: dict[str, Any], db: Session
) -> None:
    with tampering(db):
        db.execute(text("UPDATE inspections SET owner = 'mallory'"))

    read = client.get(f"/v1/inspections/{inspection['id']}", headers=OFFICER)

    assert (read.status_code, error(read)["code"]) == (409, "inspection_unreadable")


def test_a_full_draft_through_the_api_has_no_blocker_left(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    current = inspection
    reason = inspection["draft"]["reason_checks"][0]["reason"]
    events: list[dict[str, Any]] = [
        CORRECTION | {"found": "15000"},
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "confirmed",
            "type": "VAL.001",
        },
        {"kind": "reason_checked", "reason": reason, "answer": "confirmed"},
        {"kind": "checklist_ticked", "item": "invoice", "ticked": True},
        {"kind": "details_updated", "control_performed": "documentary", "documents_checked": []},
    ]
    for event in events:
        response = send(client, current, event)
        assert response.status_code == 200, response.text
        current = data(response)

    assert (current["problems"], current["blockers"]) == ([], [])
    (finding,) = current["draft"]["findings"]
    assert (finding["provenance"], finding["decision"]) == (
        {"source": "correction", "correction_id": "C1"},
        "confirmed",
    )


def test_delegated_tokens_read_inspections_without_owner_or_actors(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    from tests.support import enabled_plugin

    enabled_plugin(
        client, id="legal-assistant", kind="assistant", signals=[], base_url="http://legal.test"
    )
    issued = client.post("/v1/plugins/legal-assistant/token", headers=OFFICER)
    delegated = {"Authorization": f"Bearer {data(issued)['token']}"}
    act(client, inspection, "take-over", OTHER_OFFICER, reason="Covering the shift.")

    read = data(client.get(f"/v1/inspections/{inspection['id']}", headers=delegated))
    events = data(client.get(f"/v1/inspections/{inspection['id']}/events", headers=delegated))
    listed = client.get("/v1/inspections", params={"status": "open"}, headers=delegated)
    written = send(client, read, {"kind": "time_note_added", "note": "x"}, delegated)

    assert read["owner"] is None
    assert [event["actor"] for event in events] == [None, None]
    assert [item["inspection"]["owner"] for item in data(listed)] == [None]
    assert "officer-" not in read.__repr__() + repr(events) + listed.text
    assert written.status_code == 403


def test_administrative_corrections_are_flagged_in_the_draft(
    client: TestClient, inspection: dict[str, Any]
) -> None:
    current = data(send(client, inspection, CORRECTION | {"found": "15000"}))
    resolved = send(
        client,
        current,
        {
            "kind": "correction_resolved",
            "correction_id": "C1",
            "resolution": "administrative",
            "justification": "Keying error by the broker.",
        },
    )

    (correction,) = data(resolved)["draft"]["corrections"]
    assert correction["resolution"] == {
        "kind": "administrative",
        "finding_id": None,
        "justification": "Keying error by the broker.",
    }
    assert data(resolved)["draft"]["findings"] == []


def test_an_inspection_is_audited_only_when_opened_and_taken_over(
    client: TestClient, inspection: dict[str, Any], db: Session
) -> None:
    current = inspection
    for _ in range(3):
        current = data(send(client, current, {"kind": "time_note_added", "note": "tick"}))
    current = data(act(client, current, "pause"))
    data(act(client, current, "resume"))

    assert _audited(db) == [("inspection.opened", "officer-flo")]
    assert data(client.get("/v1/audit/verify", headers=ADMIN))["valid"] is True
