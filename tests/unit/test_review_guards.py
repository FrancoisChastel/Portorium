"""On PostgreSQL, policy and rule versions move only along the lifecycle their services follow.

Migration 0007 gives both tables what 0003 gave taxonomy and settings versions: a BEFORE INSERT
trigger that accepts only a draft without a review, an UPDATE trigger that allows only the
services' status moves and writes a review once, and CHECK constraints that hold even with the
triggers switched off. 0001's triggers (nothing removed, identity, author, policy document and
published rule content frozen) still apply.

A policy version goes from draft to active or rejected, and from active to superseded. It is
approved by someone other than its author; its author may reject (withdraw) their own draft.
Inserting a policy version is tested with taxonomy and settings versions, in
``test_version_insert_guards.py``.

A rule version is submitted (draft to in_review), then reviewed (in_review to active or rejected);
once published it moves between active and paused, and to superseded or retired. It is approved
by someone other than its author and its submitter; whoever reviews it may reject it, its author
included.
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
from tests.support import (
    ON_POSTGRES,
    POSTGRES_ONLY_REASON,
    add_rule_version,
    add_versions,
    policy_row,
    rule_row,
)

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

RULE_CREATED_AS_DRAFT = (
    "rule_versions: a version is created as a draft, without a submission or a review"
)


def _refused(engine: Engine, steps: Callable[[Connection], Any]) -> str:
    """Run ``steps(connection)`` in a transaction that must fail; nothing is kept."""
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        steps(connection)
    return str(refused.value.orig)


def _refused_statement(engine: Engine, statement: str, **parameters: Any) -> str:
    return _refused(engine, lambda connection: connection.execute(text(statement), parameters))


def _accepted(engine: Engine, statement: str, **parameters: Any) -> int:
    with engine.begin() as connection:
        count: int = connection.execute(text(statement), parameters).rowcount
        return count


def _violates(constraint: str) -> str:
    return f'violates check constraint "{constraint}"'


# --- policy versions ------------------------------------------------------------------------------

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


@pytest.mark.parametrize(
    ("reviewer", "reviewed", "comment"),
    [("admin-b", True, None), (None, True, None), (None, False, "a comment before any review")],
    ids=["reviewer", "review-time", "comment"],
)
def test_a_policy_draft_carries_no_review_even_with_the_triggers_switched_off(
    engine: Engine, reviewer: str | None, reviewed: bool, comment: str | None
) -> None:
    draft = PolicyVersion(
        document=policy_payload(),
        status="draft",
        created_by="admin",
        created_at=utcnow(),
        reviewed_by=reviewer,
        reviewed_at=utcnow() if reviewed else None,
        review_comment=comment,
    )

    def insert_without_triggers(connection: Connection) -> None:
        connection.execute(text("ALTER TABLE policy_versions DISABLE TRIGGER USER"))
        with Session(bind=connection) as session:
            session.add(draft)
            session.flush()

    message = _refused(engine, insert_without_triggers)

    assert _violates("ck_policy_versions_review") in message


# --- rule versions --------------------------------------------------------------------------------

_RULE_STATUSES = ("draft", "in_review", "rejected", "active", "paused", "superseded", "retired")


def _rule_id(status: str) -> str:
    return f"R-{status.upper()}"


@pytest.fixture
def rules(engine: Engine) -> Engine:
    """One rule per status, each with a single version that reached it through the lifecycle."""
    with Session(engine) as session:
        for status in _RULE_STATUSES:
            add_rule_version(session, 1, status, rule_id=_rule_id(status))
        session.commit()
    return engine


def _update_rule(engine: Engine, assignment: str, status: str) -> str:
    statement = f"UPDATE rule_versions SET {assignment} WHERE rule_id = :rule_id"  # noqa: S608
    return _refused_statement(engine, statement, rule_id=_rule_id(status))


def _accept_rule(engine: Engine, assignment: str, status: str) -> int:
    statement = f"UPDATE rule_versions SET {assignment} WHERE rule_id = :rule_id"  # noqa: S608
    return _accepted(engine, statement, rule_id=_rule_id(status))


def _rule(
    status: str,
    submitter: str | None = None,
    reviewer: str | None = None,
    comment: str | None = None,
    version: int = 1,
    **overrides: Any,
) -> Any:
    """A rule version written by ``author``, submitted and reviewed by whoever is named."""
    columns: dict[str, Any] = {
        "submitted_by": submitter,
        "submitted_at": utcnow() if submitter else None,
        "reviewed_by": reviewer,
        "reviewed_at": utcnow() if reviewer else None,
        "review_comment": comment,
    }
    return rule_row(version, status, **(columns | overrides))


def _insert(rule: Any, *, triggers: bool = True) -> Callable[[Connection], None]:
    def insert(connection: Connection) -> None:
        if not triggers:
            connection.execute(text("ALTER TABLE rule_versions DISABLE TRIGGER USER"))
        with Session(bind=connection) as session:
            session.add(rule)
            session.flush()

    return insert


def _rule_count(engine: Engine) -> int:
    with engine.connect() as connection:
        count: int = connection.execute(text("SELECT count(*) FROM rule_versions")).scalar_one()
        return count


@pytest.mark.parametrize(
    ("status", "submitter", "reviewer", "comment"),
    [
        ("active", None, None, None),
        ("active", "author", "reviewer", "approved elsewhere"),
        ("in_review", "author", None, None),
        ("rejected", "author", "reviewer", "no"),
        ("paused", "author", "reviewer", None),
        ("superseded", "author", "reviewer", None),
        ("retired", "author", "reviewer", None),
        ("bogus", None, None, None),
        ("draft", "author", None, None),
        ("draft", None, "author", "pre-approved"),
        ("draft", None, None, "a comment before any review"),
    ],
    ids=[
        "active-unreviewed",
        "active-reviewed",
        "in-review",
        "rejected",
        "paused",
        "superseded",
        "retired",
        "unknown-status",
        "draft-submitted",
        "draft-with-review",
        "draft-with-comment",
    ],
)
def test_a_rule_version_is_only_ever_inserted_as_a_draft_without_a_submission_or_a_review(
    engine: Engine,
    status: str,
    submitter: str | None,
    reviewer: str | None,
    comment: str | None,
) -> None:
    message = _refused(engine, _insert(_rule(status, submitter, reviewer, comment)))

    assert RULE_CREATED_AS_DRAFT in message
    assert _rule_count(engine) == 0


def test_the_published_version_cannot_be_replaced_by_an_inserted_row(engine: Engine) -> None:
    with Session(engine) as session:
        add_rule_version(session, 1, "active")
        session.commit()
    forged = _rule("active", "mallory", "mallory", "forged", version=2)

    def replace(connection: Connection) -> None:
        connection.execute(text("UPDATE rule_versions SET status = 'superseded'"))
        _insert(forged)(connection)

    assert RULE_CREATED_AS_DRAFT in _refused(engine, replace)


@pytest.mark.parametrize(
    ("status", "to"),
    [
        ("draft", "active"),
        ("draft", "rejected"),
        ("draft", "paused"),
        ("draft", "superseded"),
        ("draft", "retired"),
        ("in_review", "paused"),
        ("in_review", "superseded"),
        ("in_review", "retired"),
        ("rejected", "in_review"),
        ("rejected", "active"),
        ("active", "in_review"),
        ("active", "rejected"),
        ("paused", "rejected"),
        ("superseded", "active"),
        ("superseded", "paused"),
        ("superseded", "retired"),
        ("retired", "active"),
        ("retired", "paused"),
        ("retired", "superseded"),
        ("active", "bogus"),
    ],
)
def test_rule_status_moves_only_along_its_lifecycle(rules: Engine, status: str, to: str) -> None:
    message = _update_rule(rules, f"status = '{to}'", status)

    assert f"rule_versions: status cannot change from {status} to {to}" in message


def test_skipping_review_is_refused_even_with_a_review_written_in(rules: Engine) -> None:
    approve = (
        "status = 'active', submitted_by = 'author', submitted_at = now(),"
        " reviewed_by = 'reviewer', reviewed_at = now()"
    )

    message = _update_rule(rules, approve, "draft")

    assert "rule_versions: status cannot change from draft to active" in message


@pytest.mark.parametrize("status", [s for s in _RULE_STATUSES if s != "draft"])
def test_no_rule_version_returns_to_draft(rules: Engine, status: str) -> None:
    message = _update_rule(rules, "status = 'draft'", status)

    # 0001's trigger fires first, by name, and already refused this.
    assert "rule_versions: a version that has left draft cannot return to it" in message


@pytest.mark.parametrize(
    ("status", "assignment"),
    [
        ("in_review", "submitted_by = 'someone-else'"),
        ("in_review", "submitted_at = now()"),
        ("active", "submitted_by = NULL, submitted_at = NULL"),
        ("rejected", "submitted_by = 'someone-else'"),
        ("draft", "submitted_by = 'early', submitted_at = now()"),
        (
            "in_review",
            "status = 'active', reviewed_by = 'r', reviewed_at = now(), submitted_by = 'x'",
        ),
        ("active", "status = 'paused', submitted_at = now()"),
    ],
    ids=[
        "submitter",
        "time",
        "erased",
        "rejected-submitter",
        "draft-not-submitted",
        "on-approval",
        "on-pause",
    ],
)
def test_rule_submission_is_recorded_once_and_never_rewritten(
    rules: Engine, status: str, assignment: str
) -> None:
    message = _update_rule(rules, assignment, status)

    assert "rule_versions: a submission is recorded once" in message


@pytest.mark.parametrize(
    ("status", "assignment"),
    [
        ("active", "reviewed_by = 'mallory'"),
        ("active", "review_comment = 'rewritten'"),
        ("paused", "reviewed_at = now()"),
        ("rejected", "review_comment = NULL"),
        ("superseded", "reviewed_by = 'someone-else'"),
        ("retired", "reviewed_by = 'someone-else'"),
        ("in_review", "reviewed_by = 'early', reviewed_at = now()"),
        ("draft", "reviewed_by = 'early', reviewed_at = now()"),
        (
            "draft",
            "status = 'in_review', submitted_by = 'author', submitted_at = now(),"
            " reviewed_by = 'early', reviewed_at = now()",
        ),
        ("active", "status = 'paused', reviewed_by = 'mallory'"),
        ("paused", "status = 'active', reviewed_by = 'mallory'"),
    ],
    ids=[
        "approver",
        "comment",
        "time",
        "erased-comment",
        "superseded-approver",
        "retired-approver",
        "in-review",
        "draft",
        "on-submission",
        "on-pause",
        "on-resume",
    ],
)
def test_rule_review_is_recorded_once_and_never_rewritten(
    rules: Engine, status: str, assignment: str
) -> None:
    message = _update_rule(rules, assignment, status)

    assert "rule_versions: a review is recorded once" in message


@pytest.mark.parametrize(
    ("assignment", "constraint"),
    [
        ("", "review"),
        (", reviewed_by = 'reviewer'", "review"),
        (", reviewed_at = now()", "review"),
        (", reviewed_by = created_by, reviewed_at = now()", "two_people"),
        (", reviewed_by = submitted_by, reviewed_at = now()", "two_people"),
    ],
    ids=["by-nobody", "at-no-time", "by-no-one", "by-its-author", "by-its-submitter"],
)
def test_approving_a_rule_needs_a_reviewer_other_than_its_author_and_submitter(
    rules: Engine, assignment: str, constraint: str
) -> None:
    submit_as_someone_else = (
        "UPDATE rule_versions SET status = 'in_review', submitted_by = 'submitter',"
        " submitted_at = now() WHERE rule_id = :rule_id"
    )
    approve = f"UPDATE rule_versions SET status = 'active'{assignment} WHERE rule_id = :rule_id"  # noqa: S608

    def submit_then_approve(connection: Connection) -> None:
        for statement in (submit_as_someone_else, approve):
            connection.execute(text(statement), {"rule_id": _rule_id("draft")})

    assert _violates(f"ck_rule_versions_{constraint}") in _refused(rules, submit_then_approve)


@pytest.mark.parametrize("reviewer", ["created_by", "submitted_by"])
def test_the_author_or_submitter_may_still_reject_a_rule_in_review(
    rules: Engine, reviewer: str
) -> None:
    submit = "status = 'in_review', submitted_by = 'submitter', submitted_at = now()"
    reject = (
        f"status = 'rejected', reviewed_by = {reviewer}, reviewed_at = now(),"
        " review_comment = 'withdrawn'"
    )

    assert [_accept_rule(rules, move, "draft") for move in (submit, reject)] == [1, 1]


def test_a_rule_version_goes_through_its_whole_lifecycle(engine: Engine) -> None:
    with Session(engine) as session:
        add_rule_version(session, 1, "draft")
        session.commit()
    moves = [
        "title = 'edited in draft'",
        "status = 'in_review', submitted_by = 'author', submitted_at = now()",
        "status = 'active', reviewed_by = 'reviewer', reviewed_at = now(), review_comment = 'ok'",
        "status = 'paused'",
        "status = 'active'",
        "status = 'paused'",
        "status = 'retired'",
    ]

    accepted = [_accepted(engine, f"UPDATE rule_versions SET {move}") for move in moves]  # noqa: S608

    assert accepted == [1] * len(moves)


@pytest.mark.parametrize("status", ["active", "paused"])
def test_a_published_rule_version_can_be_superseded(rules: Engine, status: str) -> None:
    assert _accept_rule(rules, "status = 'superseded'", status) == 1


@pytest.mark.parametrize(
    ("status", "columns", "constraint"),
    [
        ("bogus", {"submitter": "author", "reviewer": "reviewer"}, "status"),
        ("in_review", {}, "submission"),
        ("active", {"reviewer": "reviewer"}, "submission"),
        (
            "active",
            {"reviewer": "reviewer", "submitter": "author", "submitted_at": None},
            "submission",
        ),
        ("draft", {"submitter": "author"}, "submission"),
        ("active", {"submitter": "author"}, "review"),
        ("rejected", {"submitter": "author"}, "review"),
        (
            "superseded",
            {"submitter": "author", "reviewer": "reviewer", "reviewed_at": None},
            "review",
        ),
        ("in_review", {"submitter": "author", "reviewer": "reviewer"}, "review"),
        ("draft", {"comment": "a comment before any review"}, "review"),
        ("active", {"submitter": "author", "reviewer": "author"}, "two_people"),
        ("paused", {"submitter": "submitter", "reviewer": "submitter"}, "two_people"),
        ("superseded", {"submitter": "author", "reviewer": "author"}, "two_people"),
        ("retired", {"submitter": "submitter", "reviewer": "submitter"}, "two_people"),
    ],
    ids=[
        "unknown-status",
        "in-review-not-submitted",
        "active-not-submitted",
        "submitted-at-no-time",
        "draft-submitted",
        "active-not-reviewed",
        "rejected-not-reviewed",
        "reviewed-at-no-time",
        "in-review-reviewed",
        "draft-with-comment",
        "active-by-its-author",
        "paused-by-its-submitter",
        "superseded-by-its-author",
        "retired-by-its-submitter",
    ],
)
def test_rule_check_constraints_hold_even_with_the_triggers_switched_off(
    engine: Engine, status: str, columns: dict[str, Any], constraint: str
) -> None:
    rule = _rule(status, **columns)

    message = _refused(engine, _insert(rule, triggers=False))

    assert _violates(f"ck_rule_versions_{constraint}") in message
