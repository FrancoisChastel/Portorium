"""On PostgreSQL, a policy version moves only along the lifecycle its service follows.

Migration 0007 gives policy versions what 0003 gave taxonomy and settings versions, which share
their lifecycle: draft to active or rejected, and active to superseded, approved by someone other
than the author, who may reject (withdraw) their own draft. An UPDATE trigger allows only those
moves and writes the review once, and CHECK constraints hold with the triggers switched off.
0001's trigger (the document, identity and author frozen) still applies. Inserting a policy version
is tested with taxonomy and settings versions, in ``test_version_insert_guards.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.decisions.policy_orm import PolicyVersion
from tests.factories import policy_payload
from tests.review_support import add_versions
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, policy_row

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)


def _refused(engine: Engine, steps: Callable[[Connection], Any]) -> str:
    """Run ``steps(connection)`` in a transaction that must fail; nothing is kept."""
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        steps(connection)
    return str(refused.value.orig)


def _refused_statement(engine: Engine, statement: str, **parameters: Any) -> str:
    return _refused(engine, lambda connection: connection.execute(text(statement), parameters))


def _violates(constraint: str) -> str:
    return f'violates check constraint "{constraint}"'


_POLICY_STATUSES = ("superseded", "active", "rejected", "draft")
"""Seeded in this order, so a version number names its status."""


@pytest.fixture
def policies(engine: Engine) -> Engine:
    with Session(engine) as session:
        add_versions(session, policy_row, _POLICY_STATUSES)
        session.commit()
    return engine


def _update_policy(engine: Engine, assignment: str, status: str) -> str:
    statement = f"UPDATE policy_versions SET {assignment} WHERE version = :version"  # noqa: S608
    return _refused_statement(engine, statement, version=_POLICY_STATUSES.index(status) + 1)


@pytest.mark.parametrize(
    ("status", "to"),
    [
        ("active", "draft"),
        ("superseded", "draft"),
        ("rejected", "draft"),
        ("rejected", "active"),
        ("superseded", "active"),
        ("active", "rejected"),
        ("superseded", "rejected"),
        ("draft", "superseded"),
        ("draft", "bogus"),
    ],
)
def test_policy_status_moves_only_forward_along_its_lifecycle(
    policies: Engine, status: str, to: str
) -> None:
    message = _update_policy(policies, f"status = '{to}'", status)

    assert f"policy_versions: status cannot change from {status} to {to}" in message


@pytest.mark.parametrize(
    ("status", "assignment"),
    [
        ("active", "reviewed_by = 'mallory'"),
        ("active", "reviewed_at = now()"),
        ("active", "review_comment = 'rewritten'"),
        ("rejected", "review_comment = NULL"),
        ("superseded", "reviewed_by = 'admin'"),
        ("draft", "reviewed_by = 'early', reviewed_at = now()"),
        ("draft", "review_comment = 'a comment before any review'"),
        ("active", "status = 'superseded', reviewed_by = 'mallory'"),
    ],
    ids=[
        "approver",
        "time",
        "comment",
        "erased-comment",
        "superseded-approver",
        "draft-review",
        "draft-comment",
        "on-supersede",
    ],
)
def test_policy_review_is_recorded_once_and_never_rewritten(
    policies: Engine, status: str, assignment: str
) -> None:
    message = _update_policy(policies, assignment, status)

    assert "policy_versions: a review is recorded once" in message


def _insert_without_triggers(
    status: str, reviewer: str | None, reviewed: bool, comment: str | None = None
) -> Callable[[Connection], None]:
    """Insert a policy version written by ``admin`` with the triggers switched off."""
    policy = PolicyVersion(
        document=policy_payload(),
        status=status,
        created_by="admin",
        created_at=utcnow(),
        reviewed_by=reviewer,
        reviewed_at=utcnow() if reviewed else None,
        review_comment=comment,
    )

    def insert(connection: Connection) -> None:
        connection.execute(text("ALTER TABLE policy_versions DISABLE TRIGGER USER"))
        with Session(bind=connection) as session:
            session.add(policy)
            session.flush()

    return insert


@pytest.mark.parametrize(
    ("reviewer", "reviewed", "comment"),
    [("admin-b", True, None), (None, True, None), (None, False, "a comment before any review")],
    ids=["reviewer", "review-time", "comment"],
)
def test_a_policy_draft_carries_no_review_even_with_the_triggers_switched_off(
    engine: Engine, reviewer: str | None, reviewed: bool, comment: str | None
) -> None:
    message = _refused(engine, _insert_without_triggers("draft", reviewer, reviewed, comment))

    assert _violates("ck_policy_versions_review") in message


@pytest.mark.parametrize("status", ["active", "superseded", "rejected"])
def test_a_policy_review_names_its_reviewer_even_with_the_triggers_switched_off(
    engine: Engine, status: str
) -> None:
    message = _refused(engine, _insert_without_triggers(status, "", reviewed=True))

    assert _violates("ck_policy_versions_review") in message


def test_a_policy_cannot_be_approved_under_an_empty_name(policies: Engine) -> None:
    supersede = "UPDATE policy_versions SET status = 'superseded' WHERE status = 'active'"
    approve_as_nobody = (
        "UPDATE policy_versions SET status = 'active', reviewed_by = '', reviewed_at = now()"
        " WHERE status = 'draft'"
    )

    def approve(connection: Connection) -> None:
        for statement in (supersede, approve_as_nobody):
            connection.execute(text(statement))

    assert _violates("ck_policy_versions_review") in _refused(policies, approve)
