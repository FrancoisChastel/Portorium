"""On PostgreSQL, a policy, taxonomy or settings version can only come into being the way the
service creates it: as a draft, reviewed later by someone else.

The UPDATE triggers of 0001, 0002 and 0003 keep a stored version from being rewritten.
These guards, added by 0003 for taxonomy and settings versions and by 0007 for policy
versions, close the other way round: writing a version that never went through review.
A BEFORE INSERT trigger refuses any new row but a draft without a review, and CHECK
constraints hold whatever the triggers do: a known status, a reviewer and a review time
out of draft, and a reviewer who is not the author once a version has been approved.
The three tables share one lifecycle; rule versions have their own, tested in
``test_review_guards.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.factories import policy_payload, settings_payload, taxonomy_payload
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)

TABLES = {
    "policy_versions": json.dumps(policy_payload()),
    "taxonomy_versions": json.dumps(taxonomy_payload()),
    "settings_versions": json.dumps(settings_payload()),
}
_INSERT = (
    "INSERT INTO {table} (document, status, created_by, created_at, reviewed_by, reviewed_at,"
    " review_comment) VALUES (CAST(:document AS jsonb), :status, :author, now(), :reviewer,"
    " CASE WHEN :reviewed THEN now() END, :comment)"
)

_APPROVE = "UPDATE {table} SET status = 'active', reviewed_by = 'admin-b', reviewed_at = now()"
_SUPERSEDE = "UPDATE {table} SET status = 'superseded' WHERE status = 'active'"

tables = pytest.mark.parametrize("table", sorted(TABLES))


def _insert(
    connection: Connection,
    table: str,
    status: str = "draft",
    author: str = "admin-a",
    reviewer: str | None = None,
    reviewed: bool = False,
    comment: str | None = None,
) -> None:
    parameters: dict[str, Any] = {
        "document": TABLES[table],
        "status": status,
        "author": author,
        "reviewer": reviewer,
        "reviewed": reviewed,
        "comment": comment,
    }
    connection.execute(text(_INSERT.format(table=table)), parameters)


def _run(connection: Connection, statement: str, table: str) -> None:
    connection.execute(text(statement.format(table=table)))


def _refused(engine: Engine, steps: Any) -> str:
    """Run ``steps(connection)`` in a transaction that must fail; nothing is kept."""
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        steps(connection)
    return str(refused.value.orig)


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        count: int = connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
        return count


def _created_as_draft(table: str) -> str:
    return f"{table}: a version is created as a draft, without a review"


@tables
@pytest.mark.parametrize(
    ("status", "reviewer", "reviewed", "comment"),
    [
        ("active", None, False, None),
        ("active", "admin-b", True, "approved elsewhere"),
        ("superseded", "admin-b", True, None),
        ("rejected", "admin-b", True, "no"),
        ("bogus", None, False, None),
        ("draft", "admin-a", True, "pre-approved"),
        ("draft", None, False, "a comment before any review"),
    ],
    ids=[
        "active-unreviewed",
        "active-reviewed",
        "superseded",
        "rejected",
        "unknown-status",
        "draft-with-review",
        "draft-with-comment",
    ],
)
def test_a_version_is_only_ever_inserted_as_a_draft_without_a_review(
    engine: Engine,
    table: str,
    status: str,
    reviewer: str | None,
    reviewed: bool,
    comment: str | None,
) -> None:
    message = _refused(
        engine,
        lambda connection: _insert(
            connection, table, status, "mallory", reviewer, reviewed, comment
        ),
    )

    assert _created_as_draft(table) in message
    assert _count(engine, table) == 0


@tables
def test_the_active_version_cannot_be_replaced_by_an_inserted_row(
    engine: Engine, table: str
) -> None:
    def replace(connection: Connection) -> None:
        _insert(connection, table)
        _run(connection, _APPROVE, table)
        _run(connection, _SUPERSEDE, table)
        _insert(connection, table, "active", "mallory", "mallory", True, "forged")

    assert _created_as_draft(table) in _refused(engine, replace)


@tables
@pytest.mark.parametrize(
    ("to", "assignment"),
    [
        ("active", ""),
        ("active", ", reviewed_by = 'admin-b'"),
        ("active", ", reviewed_at = now()"),
        ("rejected", ", review_comment = 'no'"),
    ],
    ids=["approved-by-nobody", "approved-at-no-time", "approved-by-no-one", "rejected-by-nobody"],
)
def test_leaving_draft_needs_a_reviewer_and_a_review_time(
    engine: Engine, table: str, to: str, assignment: str
) -> None:
    review = f"UPDATE {table} SET status = '{to}'{assignment}"  # noqa: S608

    def leave_draft(connection: Connection) -> None:
        _insert(connection, table)
        connection.execute(text(review))

    assert f'violates check constraint "ck_{table}_review"' in _refused(engine, leave_draft)


@tables
def test_the_author_of_a_version_cannot_be_its_approver(engine: Engine, table: str) -> None:
    approve = (
        f"UPDATE {table} SET status = 'active', reviewed_by = created_by,"  # noqa: S608
        " reviewed_at = now()"
    )

    def approve_own(connection: Connection) -> None:
        _insert(connection, table)
        connection.execute(text(approve))

    assert f'violates check constraint "ck_{table}_two_people"' in _refused(engine, approve_own)


@tables
def test_the_author_may_still_withdraw_their_own_draft(engine: Engine, table: str) -> None:
    reject = (
        f"UPDATE {table} SET status = 'rejected', reviewed_by = created_by,"  # noqa: S608
        " reviewed_at = now(), review_comment = 'withdrawn'"
    )

    with engine.begin() as connection:
        _insert(connection, table)
        connection.execute(text(reject))

    assert _count(engine, table) == 1


@tables
def test_a_version_approved_by_someone_else_is_accepted_and_can_be_superseded(
    engine: Engine, table: str
) -> None:
    with engine.begin() as connection:
        _insert(connection, table)
        _run(connection, _APPROVE, table)
        _run(connection, _SUPERSEDE, table)

    assert _count(engine, table) == 1


@tables
@pytest.mark.parametrize(
    ("status", "author", "reviewer", "reviewed", "constraint"),
    [
        ("bogus", "admin-a", "admin-b", True, "status"),
        ("active", "admin-a", None, False, "review"),
        ("superseded", "admin-a", "admin-b", False, "review"),
        ("active", "admin-a", "admin-a", True, "two_people"),
        ("superseded", "admin-a", "admin-a", True, "two_people"),
    ],
)
def test_check_constraints_hold_even_with_the_triggers_switched_off(
    engine: Engine,
    table: str,
    status: str,
    author: str,
    reviewer: str | None,
    reviewed: bool,
    constraint: str,
) -> None:
    def insert_without_triggers(connection: Connection) -> None:
        connection.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
        _insert(connection, table, status, author, reviewer, reviewed)

    message = _refused(engine, insert_without_triggers)

    assert f'violates check constraint "ck_{table}_{constraint}"' in message
