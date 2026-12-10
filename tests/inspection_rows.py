"""Inspection and report rows written straight to PostgreSQL, for the tests of its triggers.

``open_one`` stores a decision, the versions in force and an open inspection whose head is its
first event; ``sign_directly`` signs it the only way the triggers allow: a ``signed`` event, its
report, then the inspection, in one transaction.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.decisions.orm import Decision
from portorium.inspections.chain import GENESIS_HASH
from portorium.inspections.events import Paused, stored_payload
from portorium.inspections.orm import Inspection, InspectionEvent
from tests.factories import declaration_payload
from tests.inspection_drafts import Draft
from tests.review_support import add_versions
from tests.support import policy_row, settings_row, taxonomy_row

DECISION = "00000000-0000-0000-0000-000000000001"
DRAFT = Draft.opened().add(Paused())
SIGNED_HASH = "b" * 64
"""The hash of the ``signed`` event ``sign_directly`` writes at sequence 3."""
SIGNED_AT = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
"""When that event was written, and so when its report was signed."""


def inspection_row(**overrides: Any) -> Inspection:
    columns: dict[str, Any] = {
        "id": "I-1",
        "decision_id": DECISION,
        "controlling_decision_id": DECISION,
        "declaration_id": "D-2026-000001",
        "declaration_version": 1,
        "office": "NBO",
        "status": "open",
        "owner": "officer-flo",
        "opened_at": utcnow(),
        "updated_at": utcnow(),
        "closed_at": None,
        "taxonomy_version": 1,
        "settings_version": 1,
        "policy_version": 1,
        "last_sequence": 0,
        "last_hash": GENESIS_HASH,
    }
    return Inspection(**(columns | overrides))


def event_row(sequence: int) -> InspectionEvent:
    event = DRAFT.events[sequence - 1]
    return InspectionEvent(
        inspection_id="I-1",
        sequence=event.sequence,
        kind=event.kind,
        payload=stored_payload(event.payload),
        actor=event.actor,
        at=event.at,
        previous_hash=event.previous_hash,
        hash=event.hash,
    )


def _decision() -> Decision:
    return Decision(
        id=DECISION,
        declaration_id="D-2026-000001",
        declaration_version=1,
        declaration=declaration_payload(),
        policy_version=1,
        channel="red",
        control_type="physical",
        baseline_channel="red",
        baseline_control_type="physical",
        result={},
        evaluated_rules=[],
        plugin_calls=[],
        seed_id="seed",
        engine_version="0.2.0",
        decided_at=utcnow(),
        requested_by="connector",
    )


def open_one(engine: Engine) -> Engine:
    """A decision, the versions in force, and an inspection with its first event as its head."""
    with Session(engine) as session:
        add_versions(session, policy_row, ["active"])
        add_versions(session, taxonomy_row, ["active"])
        add_versions(session, settings_row, ["active"])
        session.add(_decision())
        session.flush()
        session.add(inspection_row())
        session.flush()
        session.add(event_row(1))
        session.flush()
        session.execute(
            text("UPDATE inspections SET last_sequence = 1, last_hash = :hash"),
            {"hash": DRAFT.events[0].hash},
        )
        session.commit()
    return engine


def second_event(engine: Engine) -> None:
    with Session(engine) as session:
        session.add(event_row(2))
        session.commit()


def report_values(**overrides: Any) -> dict[str, Any]:
    """The report of I-1 signed at sequence 3."""
    values: dict[str, Any] = {
        "id": "R-1",
        "inspection_id": "I-1",
        "revision": 1,
        "supersedes": None,
        "declaration_id": "D-2026-000001",
        "declaration_version": 1,
        "decision_id": DECISION,
        "controlling_decision_id": DECISION,
        "office": "NBO",
        "result": "compliant",
        "signed_by": "officer-flo",
        "signed_at": SIGNED_AT,
        "last_sequence": 3,
        "last_hash": SIGNED_HASH,
        "frozen_inputs": "{}",
        "report_sha256": "c" * 64,
    }
    return values | overrides


INSERT_SIGNED_EVENT = (
    "INSERT INTO inspection_events (inspection_id, sequence, kind, payload, actor, at,"
    " previous_hash, hash) VALUES ('I-1', 3, 'signed', CAST(:payload AS JSONB), 'officer-flo',"
    " :at, :previous, :hash)"
)
SIGNED_PAYLOAD = '{"report_id": "R-1", "revision": 1}'
INSERT_REPORT = (
    "INSERT INTO inspection_reports (id, inspection_id, revision, supersedes, declaration_id,"
    " declaration_version, decision_id, controlling_decision_id, office, result,"
    " intelligence_category, signed_by, signed_at, last_sequence, last_hash, frozen_inputs,"
    " frozen_inputs_sha256, report_builder_version, report_sha256, key_id, signature)"
    " VALUES (:id, :inspection_id, :revision, :supersedes, :declaration_id,"
    " :declaration_version, :decision_id, :controlling_decision_id, :office, :result, NULL,"
    " :signed_by, :signed_at, :last_sequence, :last_hash, CAST(:frozen_inputs AS JSONB),"
    " repeat('a', 64), 1, :report_sha256, 'kid', 'jws')"
)
SIGN_INSPECTION = (
    "UPDATE inspections SET status = 'signed', closed_at = now(), last_sequence = 3,"
    " last_hash = :hash"
)


def signed_event_values(**overrides: Any) -> dict[str, Any]:
    values = {
        "payload": SIGNED_PAYLOAD,
        "at": SIGNED_AT,
        "previous": DRAFT.events[1].hash,
        "hash": SIGNED_HASH,
    }
    return values | overrides


def signed_event(connection: Connection) -> None:
    connection.execute(text(INSERT_SIGNED_EVENT), signed_event_values())


def sign_directly(engine: Engine) -> None:
    """The second event, then in one transaction the ``signed`` event, the report and the
    inspection's move to ``signed``."""
    second_event(engine)
    with engine.begin() as connection:
        signed_event(connection)
        connection.execute(text(INSERT_REPORT), report_values())
        connection.execute(text(SIGN_INSPECTION), {"hash": SIGNED_HASH})
