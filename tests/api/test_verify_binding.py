"""Replay alone cannot see a forgery that is consistent with itself.

These tests tamper with stored rows in ways the engine would happily
reproduce, and expect verification to catch them through the hashes that
were written to the audit log when the rows were created.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.decisions import verification
from portorium.decisions.engine import DecisionResult
from portorium.decisions.orm import Decision
from portorium.decisions.policy_orm import PolicyVersion
from portorium.rules.orm import RuleVersion
from tests.factories import comparison, declaration_payload, line
from tests.support import (
    AUDITOR,
    INSPECTING_CONNECTOR,
    active_policy,
    active_rule,
    data,
    tampering,
)


def _decision(client: TestClient, **overrides: Any) -> dict[str, Any]:
    response = client.post(
        "/v1/decisions", json=declaration_payload(**overrides), headers=INSPECTING_CONNECTOR
    )
    assert response.status_code == 201, response.text
    created: dict[str, Any] = data(response)
    return created


def _verify(client: TestClient, decision_id: str) -> dict[str, Any]:
    verification: dict[str, Any] = data(
        client.post(f"/v1/decisions/{decision_id}/verify", headers=AUDITOR)
    )
    return verification


def _fields(verification: dict[str, Any]) -> set[str]:
    return {difference["field"] for difference in verification["differences"]}


@pytest.fixture
def flagged(client: TestClient) -> dict[str, Any]:
    """A footwear declaration sent to orange by a rule."""
    active_policy(client)
    active_rule(client)
    decision = _decision(client)
    assert decision["channel"] == "orange"
    return decision


def test_consistent_forgery_of_snapshot_result_and_outcome_is_detected(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    # The engine's genuine answer for a harmless variant of the same declaration, before the
    # control version 1 was given holds it (ADR 0015)...
    harmless = _decision(client, version=2, line_items=[line(hs_code="01012100")])
    genuine = {k: v for k, v in harmless["result"].items() if k not in ("unheld", "standing")}
    genuine["outcome"] = harmless["result"]["unheld"]
    assert genuine["outcome"]["channel"] == "green"
    # ...is written over the flagged decision, so that replay reproduces the forgery.
    snapshot = {**harmless["declaration"], "version": 1}
    with tampering(db):
        db.execute(
            update(Decision)
            .where(Decision.id == flagged["id"])
            .values(
                declaration=snapshot,
                result=genuine,
                channel="green",
                control_type="none",
                baseline_channel="green",
                baseline_control_type="none",
            )
        )

    verification = _verify(client, flagged["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {
        "audit.declaration_sha256",
        "audit.result_sha256",
        "audit.channel",
        "audit.control_type",
        "audit.baseline_channel",
        "audit.baseline_control_type",
        # The forged result no longer gives the rows the decision was indexed with.
        "index.decision_facts",
        "index.decision_rule_hits",
    }


def test_decision_whose_audit_entry_is_gone_is_a_mismatch(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    with tampering(db):
        db.execute(delete(AuditEntry).where(AuditEntry.entity_id == flagged["id"]))

    verification = _verify(client, flagged["id"])

    assert verification["status"] == "mismatch"
    assert verification["differences"] == [
        {"field": "audit_entry", "stored": "missing", "recomputed": None}
    ]


def test_decision_whose_audit_entry_was_edited_is_a_mismatch(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    entry = db.execute(select(AuditEntry).where(AuditEntry.entity_id == flagged["id"])).scalar_one()
    details = {**entry.details, "channel": "green"}
    with tampering(db):
        db.execute(update(AuditEntry).where(AuditEntry.seq == entry.seq).values(details=details))
        db.execute(update(Decision).where(Decision.id == flagged["id"]).values(channel="green"))

    verification = _verify(client, flagged["id"])

    assert verification["status"] == "mismatch"
    assert "audit_entry" in _fields(verification)


def test_policy_document_changed_after_approval_is_detected(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    policy = db.get(PolicyVersion, flagged["policy_version"])
    assert policy is not None
    document = copy.deepcopy(policy.document)
    document["random"]["default_rate"] = 0.5
    with tampering(db):
        policy.document = document

    verification = _verify(client, flagged["id"])

    assert verification["status"] == "mismatch"
    assert "policy" in _fields(verification)


def test_rule_content_changed_after_publication_is_detected(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    reference = flagged["evaluated_rules"][0]
    with tampering(db):
        db.execute(
            update(RuleVersion)
            .where(RuleVersion.rule_id == reference["rule_id"])
            .values(hypothesis="Rewritten after the fact")
        )

    verification = _verify(client, flagged["id"])

    assert verification["status"] == "mismatch"
    assert _fields(verification) == {f"rule:{reference['rule_id']}@1"}


def test_rule_expression_rewritten_together_with_the_decision_is_detected(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    reference = flagged["evaluated_rules"][0]
    with tampering(db):
        db.execute(
            update(RuleVersion)
            .where(RuleVersion.rule_id == reference["rule_id"])
            .values(expression=comparison("hs.chapter", "equals", "01"))
        )

    verification = _verify(client, flagged["id"])

    assert verification["status"] == "mismatch"
    assert f"rule:{reference['rule_id']}@1" in _fields(verification)
    assert "result.rule_hits" in _fields(verification)


def _changed_semantics(*args: Any, **kwargs: Any) -> DecisionResult:
    from portorium.decisions.engine import decide

    genuine = decide(*args, **kwargs)
    return genuine.model_copy(update={"warnings": ["this engine decides differently"]})


def test_mismatch_under_another_engine_version_names_both_versions(
    client: TestClient, flagged: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(verification, "ENGINE_VERSION", "9.9.9")
    monkeypatch.setattr(verification, "decide", _changed_semantics)

    outcome = _verify(client, flagged["id"])

    assert outcome["status"] == "mismatch"
    stored = flagged["engine_version"]
    assert {"field": "engine_version", "stored": stored, "recomputed": "9.9.9"} in outcome[
        "differences"
    ]
    assert "result.warnings" in _fields(outcome)


def test_another_engine_version_that_reproduces_the_decision_is_not_a_difference(
    client: TestClient, flagged: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(verification, "ENGINE_VERSION", "9.9.9")

    assert _verify(client, flagged["id"]) == {"status": "reproduced", "differences": []}


def test_mismatch_under_the_same_engine_version_does_not_mention_it(
    client: TestClient, flagged: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(verification, "decide", _changed_semantics)

    outcome = _verify(client, flagged["id"])

    assert outcome["status"] == "mismatch"
    assert "engine_version" not in _fields(outcome)


def test_audit_entries_carry_what_verification_binds_to(
    client: TestClient, db: Session, flagged: dict[str, Any]
) -> None:
    entries = {
        entry.action: entry.details
        for entry in db.execute(select(AuditEntry).order_by(AuditEntry.seq)).scalars()
    }

    assert set(entries["decision.created"]) >= {
        "declaration_sha256",
        "result_sha256",
        "channel",
        "control_type",
        "baseline_channel",
        "baseline_control_type",
        "policy_version",
        "seed_id",
        "engine_version",
    }
    created, approved = entries["policy.created"], entries["policy.approved"]
    assert created["document_sha256"] == approved["document_sha256"]
    assert len(created["document_sha256"]) == 64
    assert entries["rule.created"]["content_sha256"] == entries["rule.approved"]["content_sha256"]
