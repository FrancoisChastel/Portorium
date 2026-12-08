"""On PostgreSQL, triggers keep an inspection the head of its chain and its events append-only."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.inspections.chain import GENESIS_HASH
from tests.inspection_rows import (
    DECISION,
    DRAFT,
    inspection_row,
    open_one,
    second_event,
    sign_directly,
)
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)


@pytest.fixture
def opened(engine: Engine) -> Engine:
    """A decision, the versions in force, and an inspection with its first event as its head."""
    return open_one(engine)


def _refused(engine: Engine, statement: str, **parameters: Any) -> str:
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        connection.execute(text(statement), parameters)
    return str(refused.value.orig)


def _accepted(engine: Engine, statement: str, **parameters: Any) -> int:
    with engine.begin() as connection:
        return connection.execute(text(statement), parameters).rowcount


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"status": "paused"}, "created open"),
        ({"status": "signed", "closed_at": utcnow()}, "created open"),
        ({"last_sequence": 3}, "created open"),
        ({"last_hash": "f" * 64}, "created open"),
    ],
    ids=["paused", "signed", "with-a-head", "with-a-hash"],
)
def test_an_inspection_is_created_open_with_no_event(
    opened: Engine, overrides: dict[str, Any], message: str
) -> None:
    with Session(opened) as session:
        session.add(inspection_row(id="I-2", decision_id=DECISION, **overrides))
        with pytest.raises(DBAPIError, match=message):
            session.flush()


@pytest.mark.parametrize(
    "assignment",
    [
        "decision_id = '00000000-0000-0000-0000-000000000002'",
        "controlling_decision_id = '00000000-0000-0000-0000-000000000002'",
        "office = 'MSA'",
        "declaration_version = 2",
        "opened_at = now()",
        "taxonomy_version = taxonomy_version + 1",
        "policy_version = 2",
    ],
)
def test_what_an_inspection_was_opened_on_never_changes(opened: Engine, assignment: str) -> None:
    second_event(opened)

    message = _refused(
        opened,
        f"UPDATE inspections SET {assignment}, last_sequence = 2, last_hash = :hash",  # noqa: S608
        hash=DRAFT.events[1].hash,
    )

    assert "opened on cannot change" in message


@pytest.mark.parametrize(
    "assignment",
    ["status = 'paused'", "owner = 'mallory'", "updated_at = now()", "last_sequence = 1"],
)
def test_an_inspection_changes_only_by_appending_an_event(opened: Engine, assignment: str) -> None:
    statement = f"UPDATE inspections SET {assignment}"  # noqa: S608

    assert "appends an event" in _refused(opened, statement)


def test_the_head_must_name_the_last_stored_event(opened: Engine) -> None:
    assert "the last event" in _refused(
        opened, "UPDATE inspections SET last_sequence = 2, last_hash = :hash", hash="f" * 64
    )
    second_event(opened)
    assert "the last event" in _refused(
        opened, "UPDATE inspections SET last_sequence = 2, last_hash = :hash", hash="f" * 64
    )

    changed = _accepted(
        opened,
        "UPDATE inspections SET status = 'paused', last_sequence = 2, last_hash = :hash",
        hash=DRAFT.events[1].hash,
    )

    assert changed == 1


def test_a_signed_inspection_never_changes_and_takes_no_event(opened: Engine) -> None:
    sign_directly(opened)

    assert "signed inspection cannot change" in _refused(
        opened, "UPDATE inspections SET owner = 'mallory'"
    )
    message = _refused(
        opened,
        "INSERT INTO inspection_events (inspection_id, sequence, kind, payload, actor, at,"
        " previous_hash, hash) VALUES ('I-1', 3, 'resumed', '{}', 'officer-flo', now(),"
        " :previous, :hash)",
        previous=DRAFT.events[1].hash,
        hash="a" * 64,
    )
    assert "takes no event" in message


@pytest.mark.parametrize(
    ("sequence", "previous", "message"),
    [
        (1, GENESIS_HASH, "duplicate key"),
        (2, "f" * 64, "names its hash"),
        (3, GENESIS_HASH, "names its hash"),
    ],
    ids=["same-place", "wrong-previous", "gap"],
)
def test_an_event_follows_the_last_one(
    opened: Engine, sequence: int, previous: str, message: str
) -> None:
    refused = _refused(
        opened,
        "INSERT INTO inspection_events (inspection_id, sequence, kind, payload, actor, at,"
        " previous_hash, hash) VALUES ('I-1', :sequence, 'paused', '{}', 'officer-flo', now(),"
        " :previous, :hash)",
        sequence=sequence,
        previous=previous,
        hash="a" * 64,
    )

    assert message in refused


def test_a_declaration_has_at_most_one_inspection_being_drafted(opened: Engine) -> None:
    with Session(opened) as session:
        session.add(inspection_row(id="I-2"))
        with pytest.raises(DBAPIError, match="uq_inspections_declaration_unsigned"):
            session.flush()
    sign_directly(opened)

    with Session(opened) as session:
        session.add(inspection_row(id="I-2"))
        session.commit()


def test_the_first_event_follows_no_other(opened: Engine) -> None:
    sign_directly(opened)
    with Session(opened) as session:
        session.add(inspection_row(id="I-2"))
        session.commit()

    message = _refused(
        opened,
        "INSERT INTO inspection_events (inspection_id, sequence, kind, payload, actor, at,"
        " previous_hash, hash) VALUES ('I-2', 1, 'opened', '{}', 'officer-flo', now(),"
        " :previous, :hash)",
        previous=DRAFT.events[1].hash,
        hash="a" * 64,
    )

    assert "follows no other" in message


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE inspection_events SET actor = 'mallory'",
        "UPDATE inspection_events SET payload = '{}'",
        "DELETE FROM inspection_events",
        "TRUNCATE inspection_events",
        "DELETE FROM inspections",
        "TRUNCATE inspections CASCADE",
    ],
)
def test_events_and_inspections_are_never_removed_or_rewritten(
    opened: Engine, statement: str
) -> None:
    assert "append-only" in _refused(opened, statement)


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        ("status = 'closed'", "ck_inspections_status"),
        ("closed_at = now()", "ck_inspections_closed"),
    ],
)
def test_check_constraints_hold_with_the_triggers_switched_off(
    opened: Engine, assignment: str, constraint: str
) -> None:
    statement = text(f"UPDATE inspections SET {assignment}")  # noqa: S608
    with opened.begin() as connection:
        connection.execute(text("ALTER TABLE inspections DISABLE TRIGGER USER"))
        with pytest.raises(DBAPIError, match=constraint):
            connection.execute(statement)
