"""The database itself refuses states the services are written to avoid."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from portorium.db import utcnow
from portorium.rules import service as rules_service
from portorium.rules.orm import RuleVersion
from tests.support import (
    AUTHOR,
    add_versions,
    draft_rule,
    error,
    policy_row,
    rule_payload,
    rule_row,
    settings_row,
    taxonomy_row,
)


@pytest.mark.parametrize(
    ("first", "second"),
    [("active", "active"), ("active", "paused"), ("draft", "in_review"), ("draft", "draft")],
)
def test_rule_cannot_have_two_published_or_two_open_versions(
    session: Session, first: str, second: str
) -> None:
    session.add(rule_row(1, first))
    session.flush()
    session.add(rule_row(2, second))

    with pytest.raises(IntegrityError):
        session.flush()


def test_rule_history_may_hold_many_closed_versions_beside_one_of_each_kind(
    session: Session,
) -> None:
    statuses = ["superseded", "superseded", "rejected", "retired", "active", "draft"]
    session.add_all(rule_row(n, status) for n, status in enumerate(statuses, start=1))

    session.flush()

    assert session.query(RuleVersion).count() == len(statuses)


def test_non_mandatory_rule_cannot_be_stored_without_an_expiry(session: Session) -> None:
    session.add(rule_row(1, "draft", mandatory=False, valid_until=None))

    with pytest.raises(IntegrityError):
        session.flush()


def test_only_one_policy_can_be_active(session: Session) -> None:
    session.add_all([policy_row("active"), policy_row("superseded"), policy_row("draft")])
    session.flush()
    session.add(policy_row("active"))

    with pytest.raises(IntegrityError):
        session.flush()


def _approve(version: Any) -> None:
    version.status = "active"
    version.reviewed_by, version.reviewed_at = "reviewer", utcnow()


@pytest.mark.parametrize("row", [taxonomy_row, settings_row], ids=["taxonomy", "settings"])
def test_only_one_taxonomy_or_settings_version_can_be_active(
    session: Session, row: Callable[[str], Any]
) -> None:
    statuses = ["active", "superseded", "superseded", "rejected", "draft", "draft"]
    *_, draft = add_versions(session, row, statuses)
    _approve(draft)

    with pytest.raises(IntegrityError):
        session.flush()


def test_constraint_violation_that_slips_past_a_service_is_a_conflict_not_a_crash(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    rule = draft_rule(client)
    # Stands in for a concurrent request that created its draft after this one checked.
    monkeypatch.setattr(rules_service, "OPEN_STATUSES", ())

    response = client.post(
        f"/v1/rules/{rule['rule_id']}/versions", json=rule_payload(), headers=AUTHOR
    )

    assert response.status_code == 409
    assert error(response) == {
        "code": "conflict",
        "message": "The change conflicts with the current state. Reload and try again.",
        "details": None,
    }
