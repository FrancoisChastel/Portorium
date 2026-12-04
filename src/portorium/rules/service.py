"""Writing and reading rule versions, and selecting the ones that apply to a declaration."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.service import digest
from portorium.db import utcnow
from portorium.declarations.models import Declaration
from portorium.errors import Conflict, Forbidden, NotFound
from portorium.rules.checks import ensure_valid_expression
from portorium.rules.expression import dump_expression, parse_expression
from portorium.rules.models import EffectiveRule
from portorium.rules.orm import RuleVersion
from portorium.rules.schemas import OPEN_STATUSES, RuleContent, RuleStatus

ENTITY = "rule"
_ID_BYTES = 5


def new_rule_id() -> str:
    return "R-" + secrets.token_hex(_ID_BYTES).upper()


def _columns(content: RuleContent) -> dict[str, Any]:
    return {
        "title": content.title,
        "hypothesis": content.hypothesis,
        "expression": dump_expression(content.expression),
        "channel": content.channel,
        "control_type": content.control_type,
        "mandatory": content.mandatory,
        "valid_from": content.valid_from,
        "valid_until": content.valid_until,
        "scope_offices": list(content.scope_offices),
        "scope_flows": [flow.value for flow in content.scope_flows],
        "legal_basis": content.legal_basis,
        "tags": list(content.tags),
    }


def _utc_iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(UTC).isoformat()


def content_fingerprint(rule: RuleVersion) -> str:
    """SHA-256 of a version's content, recorded in the audit log.

    It ties each lifecycle entry to the exact content it was about, so a
    later change to a published version's row can be detected.
    """
    content = {
        "title": rule.title,
        "hypothesis": rule.hypothesis,
        "expression": rule.expression,
        "channel": rule.channel,
        "control_type": rule.control_type,
        "mandatory": rule.mandatory,
        "valid_from": _utc_iso(rule.valid_from),
        "valid_until": _utc_iso(rule.valid_until),
        "scope_offices": rule.scope_offices,
        "scope_flows": rule.scope_flows,
        "legal_basis": rule.legal_basis,
        "tags": rule.tags,
    }
    return digest(content)


def audit_details(rule: RuleVersion, **extra: Any) -> dict[str, Any]:
    return {"version": rule.version, "content_sha256": content_fingerprint(rule), **extra}


def _new_draft(rule_id: str, version: int, content: RuleContent, actor: str) -> RuleVersion:
    return RuleVersion(
        rule_id=rule_id,
        version=version,
        status=RuleStatus.DRAFT.value,
        created_by=actor,
        created_at=utcnow(),
        **_columns(content),
    )


def create_rule(session: Session, content: RuleContent, actor: str) -> RuleVersion:
    ensure_valid_expression(content.expression)
    rule = _new_draft(new_rule_id(), 1, content, actor)
    session.add(rule)
    audit.append(session, actor, "rule.created", ENTITY, rule.rule_id, audit_details(rule))
    return rule


def create_version(session: Session, rule_id: str, content: RuleContent, actor: str) -> RuleVersion:
    """Start the next version. Only one version of a rule is written or reviewed at a time."""
    ensure_valid_expression(content.expression)
    existing = list(
        session.execute(
            select(RuleVersion)
            .where(RuleVersion.rule_id == rule_id)
            .order_by(RuleVersion.version)
            .with_for_update()
        ).scalars()
    )
    if not existing:
        raise NotFound(f"Rule {rule_id} does not exist.")
    if any(version.status in OPEN_STATUSES for version in existing):
        raise Conflict("This rule already has a version in draft or in review.")
    rule = _new_draft(rule_id, existing[-1].version + 1, content, actor)
    session.add(rule)
    audit.append(session, actor, "rule.version_created", ENTITY, rule_id, audit_details(rule))
    return rule


def get_version(session: Session, rule_id: str, version: int, *, lock: bool = False) -> RuleVersion:
    statement = select(RuleVersion).where(
        RuleVersion.rule_id == rule_id, RuleVersion.version == version
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    rule = session.execute(statement).scalar_one_or_none()
    if rule is None:
        raise NotFound(f"Rule {rule_id} has no version {version}.")
    return rule


def update_version(
    session: Session, rule_id: str, version: int, content: RuleContent, actor: str
) -> RuleVersion:
    ensure_valid_expression(content.expression)
    rule = get_version(session, rule_id, version, lock=True)
    if rule.created_by != actor:
        # Otherwise a second person could rewrite a draft and then approve
        # what is, in fact, their own work.
        raise Forbidden("Only the author of a draft can edit it.")
    if rule.status != RuleStatus.DRAFT:
        raise Conflict(
            f"Only a draft can be edited; this version is {rule.status}. Create a new version."
        )
    for column, value in _columns(content).items():
        setattr(rule, column, value)
    audit.append(session, actor, "rule.updated", ENTITY, rule_id, audit_details(rule))
    return rule


def latest_version(session: Session, rule_id: str) -> RuleVersion:
    statement = (
        select(RuleVersion)
        .where(RuleVersion.rule_id == rule_id)
        .order_by(RuleVersion.version.desc())
        .limit(1)
    )
    rule = session.execute(statement).scalar_one_or_none()
    if rule is None:
        raise NotFound(f"Rule {rule_id} does not exist.")
    return rule


def list_versions(
    session: Session, status: RuleStatus | None, limit: int, offset: int
) -> tuple[list[RuleVersion], int]:
    """Every version in ``status``, or the latest version of each rule when no status is given."""
    statement = select(RuleVersion)
    if status is not None:
        statement = statement.where(RuleVersion.status == status.value)
    else:
        latest = (
            select(RuleVersion.rule_id, func.max(RuleVersion.version).label("version"))
            .group_by(RuleVersion.rule_id)
            .subquery()
        )
        statement = statement.join(
            latest,
            (RuleVersion.rule_id == latest.c.rule_id) & (RuleVersion.version == latest.c.version),
        )
    total = session.execute(select(func.count()).select_from(statement.subquery())).scalar_one()
    page = statement.order_by(RuleVersion.rule_id, RuleVersion.version.desc())
    return list(session.execute(page.limit(limit).offset(offset)).scalars()), total


def to_effective(rule: RuleVersion) -> EffectiveRule:
    return EffectiveRule(
        rule_id=rule.rule_id,
        version=rule.version,
        title=rule.title,
        expression=parse_expression(rule.expression),
        channel=rule.channel,
        control_type=rule.control_type,
        mandatory=rule.mandatory,
    )


def _in_scope(rule: RuleVersion, declaration: Declaration) -> bool:
    """An empty scope list means the rule applies everywhere."""
    office_ok = not rule.scope_offices or declaration.office in rule.scope_offices
    flow_ok = not rule.scope_flows or declaration.flow.value in rule.scope_flows
    return office_ok and flow_ok


def effective_rules(
    session: Session, declaration: Declaration, at: datetime
) -> list[EffectiveRule]:
    """Active versions that are inside ``[valid_from, valid_until)`` at ``at`` and in scope."""
    statement = (
        select(RuleVersion)
        .where(
            RuleVersion.status == RuleStatus.ACTIVE.value,
            RuleVersion.valid_from <= at,
            (RuleVersion.valid_until.is_(None)) | (RuleVersion.valid_until > at),
        )
        .order_by(RuleVersion.rule_id)
    )
    candidates = session.execute(statement).scalars()
    return [to_effective(rule) for rule in candidates if _in_scope(rule, declaration)]
