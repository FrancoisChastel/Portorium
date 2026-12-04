"""Policy versions: drafted by one administrator, put into effect by another."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.service import digest
from portorium.db import utcnow
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.errors import Conflict, NotFound, SeparationOfDuties
from portorium.rules.orm import RuleVersion
from portorium.rules.schemas import LIVE_STATUSES

ENTITY = "policy"
DRAFT, ACTIVE, SUPERSEDED, REJECTED = "draft", "active", "superseded", "rejected"


class PolicyVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    document: dict[str, Any]
    status: str
    created_by: str
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_comment: str | None


def document_of(policy: PolicyVersion) -> PolicyDocument:
    return PolicyDocument.model_validate(policy.document)


def create_policy(session: Session, document: PolicyDocument, actor: str) -> PolicyVersion:
    policy = PolicyVersion(
        document=document.model_dump(mode="json"),
        status=DRAFT,
        created_by=actor,
        created_at=utcnow(),
    )
    session.add(policy)
    session.flush()
    details = {"document_sha256": digest(policy.document)}
    audit.append(session, actor, "policy.created", ENTITY, str(policy.version), details)
    return policy


def get_policy(session: Session, version: int, *, lock: bool = False) -> PolicyVersion:
    statement = select(PolicyVersion).where(PolicyVersion.version == version)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    policy = session.execute(statement).scalar_one_or_none()
    if policy is None:
        raise NotFound(f"Policy version {version} does not exist.")
    return policy


def active_policy(session: Session) -> PolicyVersion | None:
    return session.execute(
        select(PolicyVersion).where(PolicyVersion.status == ACTIVE)
    ).scalar_one_or_none()


def active_document(session: Session) -> PolicyDocument | None:
    policy = active_policy(session)
    return None if policy is None else document_of(policy)


def list_policies(session: Session, limit: int, offset: int) -> tuple[list[PolicyVersion], int]:
    total = session.execute(select(func.count()).select_from(PolicyVersion)).scalar_one()
    statement = select(PolicyVersion).order_by(PolicyVersion.version.desc())
    return list(session.execute(statement.limit(limit).offset(offset)).scalars()), total


def _draft(session: Session, version: int, verb: str) -> PolicyVersion:
    policy = get_policy(session, version, lock=True)
    if policy.status != DRAFT:
        raise Conflict(f"Only a draft policy can be {verb}; this one is {policy.status}.")
    return policy


def _ensure_rules_fit(session: Session, document: PolicyDocument) -> None:
    """A published rule must never recommend an outcome the policy cannot express."""
    rules = session.execute(
        select(RuleVersion)
        .where(RuleVersion.status.in_([status.value for status in LIVE_STATUSES]))
        .order_by(RuleVersion.rule_id)
    ).scalars()
    orphans = [
        {
            "rule_id": rule.rule_id,
            "version": rule.version,
            "channel": rule.channel,
            "control_type": rule.control_type,
        }
        for rule in rules
        if not document.knows(rule.channel, rule.control_type)
    ]
    if orphans:
        raise Conflict(
            "Published rules recommend channels or control types this policy does not define.",
            details={"rules": orphans},
        )


def approve_policy(
    session: Session, version: int, actor: str, comment: str | None
) -> PolicyVersion:
    policy = _draft(session, version, "approved")
    if actor == policy.created_by:
        raise SeparationOfDuties("A policy cannot be approved by the person who wrote it.")
    _ensure_rules_fit(session, document_of(policy))
    previous = active_policy(session)
    if previous is not None:
        # Flushed first so the single-active index never sees two active rows.
        previous.status = SUPERSEDED
        session.flush()
    policy.status = ACTIVE
    policy.reviewed_by = actor
    policy.reviewed_at = utcnow()
    policy.review_comment = comment
    details = {
        "supersedes": previous.version if previous else None,
        "comment": comment,
        "document_sha256": digest(policy.document),
    }
    audit.append(session, actor, "policy.approved", ENTITY, str(version), details)
    return policy


def reject_policy(session: Session, version: int, actor: str, comment: str) -> PolicyVersion:
    policy = _draft(session, version, "rejected")
    policy.status = REJECTED
    policy.reviewed_by = actor
    policy.reviewed_at = utcnow()
    policy.review_comment = comment
    audit.append(session, actor, "policy.rejected", ENTITY, str(version), {"comment": comment})
    return policy
