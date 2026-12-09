"""On PostgreSQL, triggers keep settings versions as the service writes them.

The rules are the taxonomy's (migration 0002), applied by migration 0003 to
``settings_versions``: nothing is removed, a document never changes, the status
only moves forward, and a review is written once.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from tests.factories import settings_payload
from tests.review_support import add_versions
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, settings_row

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

_STATUSES = ("superseded", "active", "rejected", "draft")
"""Seeded in this order, so a version number names its status."""
_EDITED = json.dumps(settings_payload(report_language="fr"))
_NEW_DOCUMENT = "document = CAST(:document AS jsonb)"


@pytest.fixture
def versions(engine: Engine) -> Engine:
    with Session(engine) as session:
        add_versions(session, settings_row, _STATUSES)
        session.commit()
    return engine


def _refused(engine: Engine, statement: str, **parameters: Any) -> str:
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        connection.execute(text(statement), parameters)
    return str(refused.value.orig)


def _accepted(engine: Engine, statement: str) -> int:
    with engine.begin() as connection:
        count: int = connection.execute(text(statement)).rowcount
        return count


def _update(engine: Engine, assignment: str, status: str, **parameters: Any) -> str:
    statement = f"UPDATE settings_versions SET {assignment} WHERE version = :version"  # noqa: S608
    return _refused(engine, statement, version=_STATUSES.index(status) + 1, **parameters)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM settings_versions WHERE status = 'draft'",
        "DELETE FROM settings_versions WHERE status = 'superseded'",
        "TRUNCATE settings_versions",
    ],
)
def test_settings_versions_cannot_be_removed(versions: Engine, statement: str) -> None:
    message = _refused(versions, statement)

    assert "settings_versions is append-only" in message
    with versions.connect() as connection:
        count = connection.execute(text("SELECT count(*) FROM settings_versions")).scalar_one()
    assert count == len(_STATUSES)


@pytest.mark.parametrize("status", _STATUSES)
def test_settings_document_never_changes_even_in_draft(versions: Engine, status: str) -> None:
    message = _update(versions, _NEW_DOCUMENT, status, document=_EDITED)

    assert "settings_versions: the identity, document and author" in message


@pytest.mark.parametrize(("status", "to"), [("active", "superseded"), ("draft", "active")])
def test_settings_document_cannot_change_with_a_status_change(
    versions: Engine, status: str, to: str
) -> None:
    assignment = f"status = '{to}', {_NEW_DOCUMENT}"

    assert "document" in _update(versions, assignment, status, document=_EDITED)


@pytest.mark.parametrize(
    ("status", "to"),
    [
        ("rejected", "active"),
        ("superseded", "active"),
        ("active", "draft"),
        ("rejected", "draft"),
        ("superseded", "draft"),
        ("active", "rejected"),
        ("draft", "superseded"),
        ("superseded", "rejected"),
        ("draft", "retired"),
    ],
)
def test_settings_status_moves_only_forward_along_the_lifecycle(
    versions: Engine, status: str, to: str
) -> None:
    message = _update(versions, f"status = '{to}'", status)

    assert f"settings_versions: status cannot change from {status} to {to}" in message


@pytest.mark.parametrize(
    ("status", "assignment"),
    [
        ("active", "reviewed_by = 'mallory'"),
        ("active", "review_comment = 'rewritten'"),
        ("rejected", "review_comment = NULL"),
        ("superseded", "reviewed_at = now()"),
        ("draft", "reviewed_by = 'early', reviewed_at = now()"),
        ("active", "status = 'superseded', reviewed_by = 'mallory'"),
    ],
    ids=["approver", "comment", "erased-comment", "time", "draft-without-review", "on-supersede"],
)
def test_settings_review_is_recorded_once_and_never_rewritten(
    versions: Engine, status: str, assignment: str
) -> None:
    message = _update(versions, assignment, status)

    assert "settings_versions: a review is recorded once" in message


@pytest.mark.parametrize(
    "assignment", ["created_by = 'someone-else'", "created_at = now()", "version = 9"]
)
def test_identity_and_author_of_a_settings_version_never_change(
    versions: Engine, assignment: str
) -> None:
    assert "identity" in _update(versions, assignment, "draft")


def test_settings_lifecycle_moves_are_accepted(versions: Engine) -> None:
    supersede = "UPDATE settings_versions SET status = 'superseded' WHERE status = 'active'"
    approve = (
        "UPDATE settings_versions SET status = 'active', reviewed_by = 'other',"
        " reviewed_at = now(), review_comment = 'ok' WHERE status = 'draft'"
    )
    unchanged = "UPDATE settings_versions SET document = document, status = status"

    assert _accepted(versions, supersede) == 1
    assert _accepted(versions, approve) == 1
    assert _accepted(versions, unchanged) == len(_STATUSES)


def test_settings_draft_can_be_rejected_with_its_review(engine: Engine) -> None:
    with Session(engine) as session:
        session.add(settings_row("draft"))
        session.commit()
    reject = (
        "UPDATE settings_versions SET status = 'rejected', reviewed_by = 'other',"
        " reviewed_at = now(), review_comment = 'no'"
    )

    assert _accepted(engine, reject) == 1
