"""An inspection whose events were changed, cut short, extended or rewritten is refused.

The chain must verify and end at the inspection's head. Its start, and every take-over, must be
the event the audit log recorded: a chain rewritten consistently from its first event, or a
take-over forged without its audit entry, no longer matches. Before signing, the chain proves
order and integrity, not authorship (``SECURITY.md``).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.inspections.chain import event_hash
from portorium.inspections.orm import Inspection, InspectionEvent
from tests.inspections_support import OFFICER, decide, in_force, opened, send
from tests.support import data, error, tampering


@pytest.fixture
def written(client: TestClient) -> dict[str, Any]:
    """An inspection with three events."""
    in_force(client)
    current: dict[str, Any] = opened(client, decide(client)["id"])
    for note in ("One.", "Two."):
        current = data(send(client, current, {"kind": "time_note_added", "note": note}))
    return current


def _read(client: TestClient, inspection_id: str) -> tuple[Any, Any]:
    read = client.get(f"/v1/inspections/{inspection_id}", headers=OFFICER)
    events = client.get(f"/v1/inspections/{inspection_id}/events", headers=OFFICER)
    return read, events.json()["meta"]


def _append(db: Session, inspection: dict[str, Any], kind: str, payload: dict[str, Any]) -> str:
    """An event chained after the head, as a writer with the service's role could store it."""
    at, actor = utcnow(), "officer-gus"
    digest = event_hash(inspection["id"], 4, kind, payload, actor, at, inspection["hash"])
    db.add(
        InspectionEvent(
            inspection_id=inspection["id"],
            sequence=4,
            kind=kind,
            payload=payload,
            actor=actor,
            at=at,
            previous_hash=inspection["hash"],
            hash=digest,
        )
    )
    db.commit()
    return digest


def test_an_event_stored_past_the_head_is_reported(
    client: TestClient, written: dict[str, Any], db: Session
) -> None:
    _append(db, written, "time_note_added", {"note": "Slipped in."})

    read, meta = _read(client, written["id"])

    assert (read.status_code, error(read)["code"]) == (409, "inspection_unreadable")
    assert meta == {"valid": False, "first_invalid_sequence": 4}


def test_a_tail_removed_behind_the_head_is_reported(
    client: TestClient, written: dict[str, Any], db: Session
) -> None:
    with tampering(db):
        db.execute(delete(InspectionEvent).where(InspectionEvent.sequence >= 2))

    read, meta = _read(client, written["id"])

    assert (read.status_code, error(read)["code"]) == (409, "inspection_unreadable")
    assert meta == {"valid": False, "first_invalid_sequence": 2}


def test_a_take_over_without_its_audit_entry_is_refused(
    client: TestClient, written: dict[str, Any], db: Session
) -> None:
    digest = _append(db, written, "taken_over", {"reason": "Nobody said."})
    db.execute(update(Inspection).values(owner="officer-gus", last_sequence=4, last_hash=digest))
    db.commit()

    read, meta = _read(client, written["id"])

    assert meta == {"valid": True, "first_invalid_sequence": None}
    assert (read.status_code, error(read)["code"]) == (409, "inspection_unreadable")


def test_a_chain_rewritten_from_its_start_no_longer_matches_the_audit_log(
    client: TestClient, written: dict[str, Any], db: Session
) -> None:
    """Every hash is recomputed, so the chain verifies; its first event is not the one the
    audit log recorded when the inspection was opened."""
    events = list(db.execute(select(InspectionEvent).order_by(InspectionEvent.sequence)).scalars())
    previous = "0" * 64
    with tampering(db):
        for event in events:
            payload = dict(event.payload)
            if event.sequence == 1:
                payload["checklist"] = []
            digest = event_hash(
                event.inspection_id,
                event.sequence,
                event.kind,
                payload,
                event.actor,
                event.at,
                previous,
            )
            db.execute(
                update(InspectionEvent)
                .where(InspectionEvent.sequence == event.sequence)
                .values(payload=payload, previous_hash=previous, hash=digest)
            )
            previous = digest
        db.execute(text("UPDATE inspections SET last_hash = :hash"), {"hash": previous})

    read, meta = _read(client, written["id"])

    assert meta == {"valid": True, "first_invalid_sequence": None}
    assert (read.status_code, error(read)["code"]) == (409, "inspection_unreadable")
