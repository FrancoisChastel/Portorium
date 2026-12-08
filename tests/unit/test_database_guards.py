"""On PostgreSQL, triggers refuse what the application never does.

They stop the application's own role from rewriting history through a bug
or a hand-typed statement. They do not stop a role that owns the tables.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.db import utcnow
from portorium.decisions.orm import Decision
from tests.factories import comparison, declaration_payload, policy_payload, taxonomy_payload
from tests.support import ON_POSTGRES, POSTGRES_ONLY_REASON, policy_row, rule_row, taxonomy_row

pytestmark = pytest.mark.skipif(not ON_POSTGRES, reason=POSTGRES_ONLY_REASON)


def _decision_row() -> Decision:
    return Decision(
        id="00000000-0000-0000-0000-000000000001",
        declaration_id="D-1",
        declaration_version=1,
        declaration=declaration_payload(),
        policy_version=1,
        channel="orange",
        control_type="documentary",
        baseline_channel="orange",
        baseline_control_type="documentary",
        result={},
        evaluated_rules=[],
        plugin_calls=[],
        seed_id="seed",
        engine_version="0.1.0",
        decided_at=utcnow(),
        requested_by="connector",
    )


@pytest.fixture
def seeded(engine: Engine) -> Engine:
    """One row in each protected table."""
    with Session(engine) as session:
        audit.append(session, "alice", "rule.created", "rule", "R-1", {})
        session.add_all(
            [
                _decision_row(),
                rule_row(1, "superseded"),
                rule_row(2, "active"),
                rule_row(3, "draft"),
                policy_row("active"),
                policy_row("draft"),
            ]
        )
        session.commit()
    return engine


def _refused(engine: Engine, statement: str, **parameters: Any) -> str:
    with pytest.raises(DBAPIError) as refused, engine.begin() as connection:
        connection.execute(text(statement), parameters)
    return str(refused.value.orig)


def _accepted(engine: Engine, statement: str, **parameters: Any) -> int:
    with engine.begin() as connection:
        count: int = connection.execute(text(statement), parameters).rowcount
        return count


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET actor = 'mallory'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
        "UPDATE decisions SET channel = 'green'",
        "UPDATE decisions SET result = '{}'",
        "UPDATE decisions SET requested_by = 'someone-else'",
        "DELETE FROM decisions",
        "TRUNCATE decisions",
        "DELETE FROM rule_versions WHERE status = 'draft'",
        "DELETE FROM rule_versions WHERE status = 'superseded'",
        "TRUNCATE rule_versions",
        "DELETE FROM policy_versions WHERE status = 'draft'",
        "TRUNCATE policy_versions",
    ],
)
def test_history_cannot_be_changed_or_removed(seeded: Engine, statement: str) -> None:
    message = _refused(seeded, statement)

    assert "append-only" in message
    with seeded.connect() as connection:
        counts = [
            connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            for table in ("audit_log", "decisions", "rule_versions", "policy_versions")
        ]
    assert counts == [1, 1, 3, 2]


@pytest.mark.parametrize(
    "assignment",
    [
        "title = 'rewritten'",
        "hypothesis = 'rewritten'",
        "expression = CAST(:expression AS jsonb)",
        "channel = 'green'",
        "control_type = 'none'",
        "mandatory = false, valid_until = now()",
        "valid_from = now() - interval '1 year'",
        "valid_until = now()",
        "scope_offices = '[\"X\"]'",
        "scope_flows = '[\"export\"]'",
        "legal_basis = 'invented'",
        "tags = '[\"x\"]'",
    ],
)
def test_content_of_a_rule_version_is_frozen_once_it_has_left_draft(
    seeded: Engine, assignment: str
) -> None:
    parameters = {"expression": '{"type": "comparison", "field": "hs.chapter"}'}
    statement = f"UPDATE rule_versions SET {assignment} WHERE version = :version"  # noqa: S608

    for published in (1, 2):
        assert "frozen" in _refused(seeded, statement, version=published, **parameters)
    assert _accepted(seeded, statement, version=3, **parameters) == 1


def test_rule_version_lifecycle_columns_can_still_change(seeded: Engine) -> None:
    submit = (
        "UPDATE rule_versions SET status = 'in_review', submitted_by = 'author',"
        " submitted_at = now() WHERE version = 3"
    )

    assert _accepted(seeded, submit) == 1
    assert _accepted(seeded, "UPDATE rule_versions SET status = 'paused' WHERE version = 2") == 1
    assert _accepted(seeded, "UPDATE rule_versions SET status = 'retired' WHERE version = 2") == 1


@pytest.mark.parametrize(
    "assignment",
    ["created_by = 'someone-else'", "created_at = now()", "rule_id = 'R-9'", "version = 9"],
)
def test_identity_and_author_of_a_rule_version_never_change(
    seeded: Engine, assignment: str
) -> None:
    statement = f"UPDATE rule_versions SET {assignment} WHERE version = 3"  # noqa: S608

    assert "identity" in _refused(seeded, statement)


def test_published_rule_version_cannot_be_put_back_into_draft_to_be_edited(
    seeded: Engine,
) -> None:
    message = _refused(seeded, "UPDATE rule_versions SET status = 'draft' WHERE version = 2")

    assert "draft" in message


@pytest.mark.parametrize("status", ["active", "draft"])
def test_policy_document_never_changes(seeded: Engine, status: str) -> None:
    document = policy_payload(channels=["green", "red"])
    statement = (
        "UPDATE policy_versions SET document = CAST(:document AS jsonb) WHERE status = :status"
    )
    import json

    message = _refused(seeded, statement, document=json.dumps(document), status=status)

    assert "document" in message


def test_policy_author_never_changes_but_its_status_can(seeded: Engine) -> None:
    relabel = "UPDATE policy_versions SET created_by = 'someone-else' WHERE status = 'draft'"
    supersede = "UPDATE policy_versions SET status = 'superseded' WHERE status = 'active'"

    assert "document" in _refused(seeded, relabel)
    assert _accepted(seeded, supersede) == 1


def test_unchanged_content_written_again_is_not_refused(seeded: Engine) -> None:
    same_expression = comparison("hs.chapter", "equals", "64")
    import json

    statement = (
        "UPDATE rule_versions SET title = 't', expression = CAST(:expression AS jsonb),"
        " status = 'paused' WHERE version = 2"
    )

    assert _accepted(seeded, statement, expression=json.dumps(same_expression)) == 1


# --- taxonomy versions ---------------------------------------------------------------

_TAXONOMY_STATUSES = ("superseded", "active", "rejected", "draft")
"""Seeded in this order, so a version number names its status."""


@pytest.fixture
def taxonomies(engine: Engine) -> Engine:
    with Session(engine) as session:
        session.add_all([taxonomy_row(status) for status in _TAXONOMY_STATUSES])
        session.commit()
    return engine


def _document_update(version: int) -> tuple[str, dict[str, Any]]:
    edited = taxonomy_payload(languages=["en", "fr", "pt"])
    statement = (
        "UPDATE taxonomy_versions SET document = CAST(:document AS jsonb) WHERE version = :version"
    )
    return statement, {"document": json.dumps(edited), "version": version}


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM taxonomy_versions WHERE status = 'draft'",
        "DELETE FROM taxonomy_versions WHERE status = 'superseded'",
        "TRUNCATE taxonomy_versions",
    ],
)
def test_taxonomy_versions_cannot_be_removed(taxonomies: Engine, statement: str) -> None:
    message = _refused(taxonomies, statement)

    assert "append-only" in message
    with taxonomies.connect() as connection:
        count = connection.execute(text("SELECT count(*) FROM taxonomy_versions")).scalar_one()
    assert count == len(_TAXONOMY_STATUSES)


@pytest.mark.parametrize("status", ["superseded", "active", "rejected"])
def test_taxonomy_document_is_frozen_once_it_has_left_draft(
    taxonomies: Engine, status: str
) -> None:
    statement, parameters = _document_update(_TAXONOMY_STATUSES.index(status) + 1)

    assert "frozen" in _refused(taxonomies, statement, **parameters)


def test_taxonomy_document_can_change_while_it_is_a_draft(taxonomies: Engine) -> None:
    statement, parameters = _document_update(_TAXONOMY_STATUSES.index("draft") + 1)

    assert _accepted(taxonomies, statement, **parameters) == 1


def test_taxonomy_version_that_has_left_draft_cannot_return_to_it(taxonomies: Engine) -> None:
    message = _refused(
        taxonomies, "UPDATE taxonomy_versions SET status = 'draft' WHERE version = 2"
    )

    assert "draft" in message


@pytest.mark.parametrize(
    "assignment", ["created_by = 'someone-else'", "created_at = now()", "version = 9"]
)
def test_identity_and_author_of_a_taxonomy_version_never_change(
    taxonomies: Engine, assignment: str
) -> None:
    statement = f"UPDATE taxonomy_versions SET {assignment} WHERE status = 'draft'"  # noqa: S608

    assert "identity" in _refused(taxonomies, statement)


def test_taxonomy_lifecycle_columns_can_still_change(taxonomies: Engine) -> None:
    supersede = "UPDATE taxonomy_versions SET status = 'superseded' WHERE status = 'active'"
    approve = (
        "UPDATE taxonomy_versions SET status = 'active', reviewed_by = 'other',"
        " reviewed_at = now(), review_comment = 'ok' WHERE status = 'draft'"
    )
    unchanged = "UPDATE taxonomy_versions SET document = document WHERE status = 'active'"

    assert _accepted(taxonomies, supersede) == 1
    assert _accepted(taxonomies, approve) == 1
    assert _accepted(taxonomies, unchanged) == 1
