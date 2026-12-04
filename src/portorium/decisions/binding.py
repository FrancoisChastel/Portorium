"""What ties a stored decision to the audit log.

Replaying a decision shows that its stored result follows from its stored
inputs. It cannot show that those inputs are the ones the decision was
really taken on: someone who rewrites the snapshot and the result together
produces a row that replays perfectly. So when a decision, a policy or a
rule version is written, a hash of its content goes into the audit log, and
verification compares the rows with those hashes.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry
from portorium.audit.service import digest, recomputed_hash
from portorium.decisions.orm import Decision
from portorium.decisions.policy_orm import PolicyVersion
from portorium.rules.orm import RuleVersion
from portorium.rules.service import ENTITY as RULE_ENTITY
from portorium.rules.service import content_fingerprint

ENTITY = "decision"
DECISION_CREATED = "decision.created"
POLICY_ENTITY = "policy"
_DOCUMENT_HASH = "document_sha256"
_CONTENT_HASH = "content_sha256"


class Difference(BaseModel):
    """One thing verification found. For a check against the audit log,
    ``stored`` is what the row says and ``recomputed`` what the log recorded."""

    field: str
    stored: Any
    recomputed: Any


def bound_facts(decision: Decision) -> dict[str, Any]:
    """What the audit entry of a decision records, and what verification later
    recomputes from the row. The declaration and the result enter the log as
    hashes only: the log is read more widely than decisions are."""
    return {
        "declaration_id": decision.declaration_id,
        "declaration_version": decision.declaration_version,
        "policy_version": decision.policy_version,
        "channel": decision.channel,
        "control_type": decision.control_type,
        "baseline_channel": decision.baseline_channel,
        "baseline_control_type": decision.baseline_control_type,
        "seed_id": decision.seed_id,
        "engine_version": decision.engine_version,
        "declaration_sha256": digest(decision.declaration),
        "result_sha256": digest(decision.result),
        "evaluated_rules_sha256": digest(decision.evaluated_rules),
        "plugin_calls_sha256": digest(decision.plugin_calls),
    }


def _decision_differences(session: Session, decision: Decision) -> list[Difference]:
    entry = session.execute(
        select(AuditEntry)
        .where(
            AuditEntry.action == DECISION_CREATED,
            AuditEntry.entity_type == ENTITY,
            AuditEntry.entity_id == decision.id,
        )
        .order_by(AuditEntry.seq)
        .limit(1)
    ).scalar_one_or_none()
    if entry is None:
        return [Difference(field="audit_entry", stored="missing", recomputed=None)]
    differences = []
    if entry.hash != recomputed_hash(entry):
        differences.append(Difference(field="audit_entry", stored="altered", recomputed=None))
    for key, value in bound_facts(decision).items():
        recorded = entry.details.get(key)
        if recorded != value:
            differences.append(Difference(field=f"audit.{key}", stored=value, recomputed=recorded))
    return differences


def _policy_difference(session: Session, decision: Decision) -> Difference | None:
    policy = session.get(PolicyVersion, decision.policy_version)
    entries = session.execute(
        select(AuditEntry)
        .where(
            AuditEntry.entity_type == POLICY_ENTITY,
            AuditEntry.entity_id == str(decision.policy_version),
        )
        .order_by(AuditEntry.seq.desc())
    ).scalars()
    recorded = next(
        (entry.details[_DOCUMENT_HASH] for entry in entries if _DOCUMENT_HASH in entry.details),
        None,
    )
    actual = None if policy is None else digest(policy.document)
    if actual is None or actual != recorded:
        return Difference(field="policy", stored=actual, recomputed=recorded)
    return None


def rule_references(decision: Decision) -> list[tuple[str, int]]:
    """The well-formed ``(rule_id, version)`` pairs among the stored references."""
    stored = decision.evaluated_rules if isinstance(decision.evaluated_rules, list) else []
    pairs = [
        (item.get("rule_id"), item.get("version")) for item in stored if isinstance(item, dict)
    ]
    return [
        (rule_id, version)
        for rule_id, version in pairs
        if isinstance(rule_id, str) and isinstance(version, int)
    ]


def _recorded_rule_hashes(
    session: Session, rule_ids: Collection[str]
) -> dict[tuple[str, object], str]:
    """For each rule version, the content hash in its latest audit entry that carries one."""
    entries = session.execute(
        select(AuditEntry)
        .where(AuditEntry.entity_type == RULE_ENTITY, AuditEntry.entity_id.in_(rule_ids))
        .order_by(AuditEntry.seq)
    ).scalars()
    return {
        (entry.entity_id, entry.details.get("version")): entry.details[_CONTENT_HASH]
        for entry in entries
        if _CONTENT_HASH in entry.details
    }


def _rule_differences(session: Session, decision: Decision) -> list[Difference]:
    references = rule_references(decision)
    recorded = _recorded_rule_hashes(session, {rule_id for rule_id, _ in references})
    differences = []
    for rule_id, version in references:
        rule = session.get(RuleVersion, (rule_id, version))
        actual = None if rule is None else content_fingerprint(rule)
        expected = recorded.get((rule_id, version))
        if actual is None or actual != expected:
            field = f"rule:{rule_id}@{version}"
            differences.append(Difference(field=field, stored=actual, recomputed=expected))
    return differences


def binding_differences(session: Session, decision: Decision) -> list[Difference]:
    """Every way the decision, its policy or its rules differ from what the audit log recorded."""
    differences = _decision_differences(session, decision)
    policy = _policy_difference(session, decision)
    if policy is not None:
        differences.append(policy)
    return [*differences, *_rule_differences(session, decision)]
