"""On PostgreSQL, a report is written once, as its inspection is signed, and never changed."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.inspection_rows import (
    DRAFT,
    INSERT_REPORT,
    INSERT_SIGNED_EVENT,
    SIGN_INSPECTION,
    SIGNED_AT,
    SIGNED_HASH,
    inspection_row,
    open_one,
    report_values,
    second_event,
    sign_directly,
    signed_event_values,
)
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)


@pytest.fixture
def ready(engine: Engine) -> Engine:
    """An open inspection with two events, ready to be signed."""
    open_one(engine)
    second_event(engine)
    return engine


def _run(engine: Engine, steps: tuple[tuple[str, dict[str, Any]], ...]) -> None:
    with engine.begin() as connection:
        for statement, parameters in steps:
            connection.execute(text(statement), parameters)


def _refused(engine: Engine, *steps: tuple[str, dict[str, Any]]) -> str:
    """Run ``steps`` in one transaction, which must fail (at the latest when it commits)."""
    with pytest.raises(DBAPIError) as refused:
        _run(engine, steps)
    return str(refused.value.orig)


SIGNED_EVENT = INSERT_SIGNED_EVENT.replace("'signed'", ":kind")


def _event(kind: str = "signed", **overrides: Any) -> tuple[str, dict[str, Any]]:
    return SIGNED_EVENT, signed_event_values(kind=kind, **overrides)


def _report(**overrides: Any) -> tuple[str, dict[str, Any]]:
    return INSERT_REPORT, report_values(**overrides)


SIGN = (SIGN_INSPECTION, {"hash": SIGNED_HASH})


def test_signing_writes_the_event_the_report_and_the_inspection_together(ready: Engine) -> None:
    _run(ready, (_event(), _report(), SIGN))

    with ready.connect() as connection:
        status = connection.execute(text("SELECT status FROM inspections")).scalar_one()
    assert status == "signed"


def test_a_report_without_its_inspection_signed_in_the_same_transaction_is_refused(
    ready: Engine,
) -> None:
    assert "signed with it, at its head" in _refused(ready, _event(), _report())


def test_a_report_of_an_inspection_already_signed_is_refused(ready: Engine) -> None:
    _run(ready, (_event(), _report(), SIGN))

    message = _refused(ready, _report(id="R-2", revision=2, supersedes="R-1"))

    assert "written as its inspection is signed" in message


@pytest.mark.parametrize(
    ("event", "overrides", "message"),
    [
        ("paused", {}, "names the event that signs"),
        ("signed", {"last_hash": "f" * 64}, "names the event that signs"),
        ("signed", {"declaration_version": 2}, "what its inspection was opened on"),
        ("signed", {"office": "MSA"}, "what its inspection was opened on"),
        ("signed", {"revision": 2, "supersedes": None}, "next revision"),
        ("signed", {"id": "R-OTHER"}, "names the event that signs"),
        ("signed", {"signed_at": SIGNED_AT + timedelta(seconds=1)}, "names the event that signs"),
        ("signed", {"signed_by": "officer-gus"}, "signed by the owner"),
    ],
    ids=[
        "not-a-signed-event",
        "another-head",
        "another-version",
        "another-office",
        "not-next",
        "an-event-naming-another-report",
        "another-time",
        "not-the-owner",
    ],
)
def test_a_report_names_its_signed_event_its_inspection_and_the_next_revision(
    ready: Engine, event: str, overrides: dict[str, Any], message: str
) -> None:
    assert message in _refused(ready, _event(event), _report(**overrides), SIGN)


def test_an_inspection_is_signed_only_with_its_report_at_its_head(ready: Engine) -> None:
    without_report = _refused(ready, _event(), SIGN)
    elsewhere = _refused(
        ready,
        _event(),
        _report(),
        (SIGN_INSPECTION.replace(":hash", ":other"), {"other": "f" * 64}),
    )

    assert "signed with its report" in without_report
    assert "the last event" in elsewhere


def test_only_an_open_inspection_is_signed(ready: Engine) -> None:
    with ready.begin() as connection:
        connection.execute(
            text("UPDATE inspections SET status = 'paused', last_sequence = 2, last_hash = :h"),
            {"h": DRAFT.events[1].hash},
        )

    assert "signed with its report" in _refused(ready, _event(), _report(), SIGN)


def _revision_open(engine: Engine) -> None:
    """I-1 signed as R-1, and I-2 opened as its revision with a ``signed`` event at 3."""
    with Session(engine) as session:
        session.add(inspection_row(id="I-2"))
        session.commit()
    with engine.begin() as connection:
        signed = '{"report_id": "R-2", "revision": 2}'
        for sequence, kind, payload, previous, digest in (
            (1, "opened_as_revision", "{}", "0" * 64, "1" * 64),
            (2, "paused", "{}", "1" * 64, "2" * 64),
            (3, "signed", signed, "2" * 64, "3" * 64),
        ):
            connection.execute(
                text(
                    "INSERT INTO inspection_events (inspection_id, sequence, kind, payload,"
                    " actor, at, previous_hash, hash) VALUES ('I-2', :sequence, :kind,"
                    " CAST(:payload AS JSONB), 'officer-flo', :at, :previous, :hash)"
                ),
                {
                    "sequence": sequence,
                    "kind": kind,
                    "payload": payload,
                    "at": SIGNED_AT,
                    "previous": previous,
                    "hash": digest,
                },
            )


def test_a_revision_supersedes_the_last_report_of_its_declaration(engine: Engine) -> None:
    open_one(engine)
    sign_directly(engine)
    _revision_open(engine)
    revision = report_values(
        id="R-2", inspection_id="I-2", revision=2, supersedes="R-1", last_hash="3" * 64
    )
    sign_revision = (
        "UPDATE inspections SET status = 'signed', closed_at = now(), last_sequence = 3,"
        " last_hash = :hash WHERE id = 'I-2'"
    )

    wrong = _refused(engine, (INSERT_REPORT, revision | {"supersedes": None}))
    with engine.begin() as connection:
        connection.execute(text(INSERT_REPORT), revision)
        connection.execute(text(sign_revision), {"hash": "3" * 64})

    assert "next revision" in wrong
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT id, revision, supersedes FROM inspection_reports"))
        assert sorted(tuple(row) for row in rows) == [("R-1", 1, None), ("R-2", 2, "R-1")]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE inspection_reports SET result = 'irregularity'",
        "UPDATE inspection_reports SET frozen_inputs = '{}'",
        "DELETE FROM inspection_reports",
        "TRUNCATE inspection_reports",
    ],
)
def test_reports_are_never_changed_or_removed(engine: Engine, statement: str) -> None:
    open_one(engine)
    sign_directly(engine)

    assert "append-only" in _refused(engine, (statement, {}))


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        ("UPDATE inspection_reports SET revision = 0", "ck_inspection_reports_revision"),
        ("UPDATE inspection_reports SET supersedes = id", "ck_inspection_reports_supersedes"),
        ("UPDATE inspection_reports SET result = 'clean'", "ck_inspection_reports_result"),
        ("UPDATE inspection_reports SET last_sequence = 1", "ck_inspection_reports_head"),
        ("UPDATE inspections SET closed_at = NULL", "ck_inspections_signed_closed"),
    ],
)
def test_check_constraints_hold_with_the_triggers_switched_off(
    engine: Engine, statement: str, constraint: str
) -> None:
    open_one(engine)
    sign_directly(engine)

    with engine.begin() as connection:
        for table in ("inspections", "inspection_reports"):
            connection.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
        with pytest.raises(DBAPIError, match=constraint):
            connection.execute(text(statement))
