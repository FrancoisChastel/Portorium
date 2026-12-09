"""Hold a new version's result at what the declaration's lower versions were given (ADR 0015).

Versions are decided in order: a version lower than one already decided is refused, so the lower
versions of a decided version never change, and verification can derive its standing again from
them. ``held`` takes the audit chain's lock first and keeps it to the commit, so the decisions of
one declaration are taken one after the other: each reads every version decided before it.
"""

from __future__ import annotations

import logging

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.decisions.engine import DecisionResult, hold
from portorium.decisions.orm import Decision
from portorium.decisions.policy import Outcome, PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.decisions.standing import Given, Standing, standing_of
from portorium.errors import StoredDecisionUnreadable, VersionOutOfOrder

logger = logging.getLogger(__name__)


class LowerVersionsUnreadable(Exception):
    """A lower version's outcome, or the policy it was decided under, no longer reads back."""


def ensure_in_order(session: Session, declaration_id: str, version: int) -> None:
    """Refuse a version lower than the highest one decided. A version already decided is answered
    from what was stored before this is asked."""
    highest: int | None = session.execute(
        select(func.max(Decision.declaration_version)).where(
            Decision.declaration_id == declaration_id
        )
    ).scalar()
    if highest is not None and highest > version:
        raise VersionOutOfOrder(
            "A higher version of this declaration is already decided. Versions are decided in "
            "order: send each amendment with a version higher than the last one decided.",
            details={"highest_version": highest},
        )


def _policies(session: Session, versions: set[int]) -> dict[int, PolicyDocument]:
    documents = {}
    for version in versions:
        policy = session.get(PolicyVersion, version)
        if policy is None:
            raise LowerVersionsUnreadable
        documents[version] = PolicyDocument.model_validate(policy.document)
    return documents


def lower_versions(session: Session, declaration_id: str, version: int) -> list[Given]:
    """What each version of the declaration lower than ``version`` was given, and its policy."""
    rows = session.execute(
        select(
            Decision.declaration_version,
            Decision.channel,
            Decision.control_type,
            Decision.policy_version,
        ).where(Decision.declaration_id == declaration_id, Decision.declaration_version < version)
    ).all()
    try:
        policies = _policies(session, {row.policy_version for row in rows})
        return [
            Given(
                version=row.declaration_version,
                outcome=Outcome(channel=row.channel, control_type=row.control_type),
                policy=policies[row.policy_version],
            )
            for row in rows
        ]
    except ValidationError:
        raise LowerVersionsUnreadable from None


def standing_for(
    session: Session, declaration_id: str, version: int, policy: PolicyDocument
) -> Standing | None:
    """The standing of ``version`` of the declaration, decided under ``policy``."""
    return standing_of(lower_versions(session, declaration_id, version), policy)


def held(
    session: Session,
    declaration_id: str,
    version: int,
    result: DecisionResult,
    policy: PolicyDocument,
) -> DecisionResult:
    """``result``, held at the standing of the declaration's lower versions.

    The chain's lock is taken first and kept until the caller commits, and versions are checked to
    be in order under it again: another version may have been decided while plugins answered.
    """
    audit.lock(session)
    ensure_in_order(session, declaration_id, version)
    try:
        standing = standing_for(session, declaration_id, version, policy)
    except LowerVersionsUnreadable:
        logger.error(
            "lower_versions_unreadable",
            extra={"declaration_id": declaration_id, "declaration_version": version},
        )
        raise StoredDecisionUnreadable(
            "A lower version of this declaration, or its policy, cannot be read back. "
            "An operator has to examine it."
        ) from None
    return hold(result, standing, policy)
