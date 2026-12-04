"""Status transitions of a rule version.

Every transition checks the current status, changes it, and appends the
audit entry in the caller's transaction. Approving and resuming put a rule
into effect, so they are refused to whoever wrote or submitted the version.
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.db import utcnow
from portorium.errors import Conflict, SeparationOfDuties
from portorium.rules.checks import ensure_publishable
from portorium.rules.orm import RuleVersion
from portorium.rules.schemas import LIVE_STATUSES, RuleStatus
from portorium.rules.service import ENTITY, audit_details, get_version

_S = RuleStatus


def _locked(
    session: Session, rule_id: str, version: int, allowed: Collection[RuleStatus], verb: str
) -> RuleVersion:
    rule = get_version(session, rule_id, version, lock=True)
    if rule.status not in allowed:
        expected = " or ".join(status.value for status in allowed)
        raise Conflict(
            f"Only a version that is {expected} can be {verb}; this one is {rule.status}."
        )
    return rule


def _ensure_independent(rule: RuleVersion, actor: str) -> None:
    if actor in {rule.created_by, rule.submitted_by}:
        raise SeparationOfDuties(
            "A rule version cannot be put into effect by the person who wrote or submitted it."
        )


def _record(session: Session, actor: str, action: str, rule: RuleVersion, **extra: object) -> None:
    audit.append(session, actor, action, ENTITY, rule.rule_id, audit_details(rule, **extra))


def submit(session: Session, rule_id: str, version: int, actor: str) -> RuleVersion:
    rule = _locked(session, rule_id, version, [_S.DRAFT], "submitted")
    ensure_publishable(session, rule)
    rule.status = _S.IN_REVIEW.value
    rule.submitted_by = actor
    rule.submitted_at = utcnow()
    _record(session, actor, "rule.submitted", rule)
    return rule


def _supersede_live_version(session: Session, rule: RuleVersion) -> int | None:
    """Retire the version this one replaces, before the new one takes its place."""
    previous = session.execute(
        select(RuleVersion)
        .where(
            RuleVersion.rule_id == rule.rule_id,
            RuleVersion.version != rule.version,
            RuleVersion.status.in_([status.value for status in LIVE_STATUSES]),
        )
        .with_for_update()
    ).scalar_one_or_none()
    if previous is None:
        return None
    previous.status = _S.SUPERSEDED.value
    session.flush()
    return previous.version


def approve(
    session: Session, rule_id: str, version: int, actor: str, comment: str | None
) -> RuleVersion:
    rule = _locked(session, rule_id, version, [_S.IN_REVIEW], "approved")
    _ensure_independent(rule, actor)
    ensure_publishable(session, rule)
    superseded = _supersede_live_version(session, rule)
    rule.status = _S.ACTIVE.value
    rule.reviewed_by = actor
    rule.reviewed_at = utcnow()
    rule.review_comment = comment
    _record(session, actor, "rule.approved", rule, supersedes=superseded, comment=comment)
    return rule


def reject(session: Session, rule_id: str, version: int, actor: str, comment: str) -> RuleVersion:
    rule = _locked(session, rule_id, version, [_S.IN_REVIEW], "rejected")
    rule.status = _S.REJECTED.value
    rule.reviewed_by = actor
    rule.reviewed_at = utcnow()
    rule.review_comment = comment
    _record(session, actor, "rule.rejected", rule, comment=comment)
    return rule


def pause(session: Session, rule_id: str, version: int, actor: str, reason: str) -> RuleVersion:
    rule = _locked(session, rule_id, version, [_S.ACTIVE], "paused")
    rule.status = _S.PAUSED.value
    _record(session, actor, "rule.paused", rule, reason=reason)
    return rule


def resume(session: Session, rule_id: str, version: int, actor: str) -> RuleVersion:
    rule = _locked(session, rule_id, version, [_S.PAUSED], "resumed")
    _ensure_independent(rule, actor)
    rule.status = _S.ACTIVE.value
    _record(session, actor, "rule.resumed", rule)
    return rule


def retire(session: Session, rule_id: str, version: int, actor: str, reason: str) -> RuleVersion:
    rule = _locked(session, rule_id, version, [_S.ACTIVE, _S.PAUSED], "retired")
    rule.status = _S.RETIRED.value
    _record(session, actor, "rule.retired", rule, reason=reason)
    return rule
