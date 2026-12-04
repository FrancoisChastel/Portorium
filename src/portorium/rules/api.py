from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.db import SessionDep
from portorium.envelope import Envelope, page_meta
from portorium.rules import lifecycle, service
from portorium.rules.evaluator import ALLOWED_OPS
from portorium.rules.features import CATALOGUE
from portorium.rules.schemas import FeatureOut, RuleContent, RuleStatus, RuleVersionOut
from portorium.schemas import MAX_INT32, Comment, OptionalComment, PositiveId, Reason

router = APIRouter(prefix="/v1", tags=["rules"])

Reader = Annotated[Principal, Depends(require(Permission.RULES_READ))]
Writer = Annotated[Principal, Depends(require(Permission.RULES_WRITE))]
Approver = Annotated[Principal, Depends(require(Permission.RULES_APPROVE))]
Pauser = Annotated[Principal, Depends(require(Permission.RULES_PAUSE))]
RuleId = Annotated[str, Path(min_length=1, max_length=64)]
Version = Annotated[PositiveId, Path()]

_VERSION = "/rules/{rule_id}/versions/{version}"


def _out(rule: object) -> Envelope[RuleVersionOut]:
    return Envelope(data=RuleVersionOut.model_validate(rule))


@router.post("/rules", status_code=201)
def create_rule(
    content: RuleContent, principal: Writer, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(service.create_rule(session, content, principal.subject))


@router.get("/rules")
def list_rules(
    principal: Reader,
    session: SessionDep,
    status: RuleStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[RuleVersionOut]]:
    """The latest version of each rule, or every version in ``status`` when it is given."""
    rules, total = service.list_versions(session, status, limit, offset)
    return Envelope(
        data=[RuleVersionOut.model_validate(rule) for rule in rules],
        meta=page_meta(total, limit, offset),
    )


@router.get("/rules/{rule_id}")
def get_rule(rule_id: RuleId, principal: Reader, session: SessionDep) -> Envelope[RuleVersionOut]:
    """The latest version of the rule, whatever its status."""
    return _out(service.latest_version(session, rule_id))


@router.post("/rules/{rule_id}/versions", status_code=201)
def create_version(
    rule_id: RuleId, content: RuleContent, principal: Writer, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(service.create_version(session, rule_id, content, principal.subject))


@router.get(_VERSION)
def get_version(
    rule_id: RuleId, version: Version, principal: Reader, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(service.get_version(session, rule_id, version))


@router.put(_VERSION)
def update_version(
    rule_id: RuleId,
    version: Version,
    content: RuleContent,
    principal: Writer,
    session: SessionDep,
) -> Envelope[RuleVersionOut]:
    return _out(service.update_version(session, rule_id, version, content, principal.subject))


@router.post(_VERSION + "/submit")
def submit(
    rule_id: RuleId, version: Version, principal: Writer, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(lifecycle.submit(session, rule_id, version, principal.subject))


@router.post(_VERSION + "/approve")
def approve(
    rule_id: RuleId,
    version: Version,
    principal: Approver,
    session: SessionDep,
    body: OptionalComment | None = None,
) -> Envelope[RuleVersionOut]:
    comment = body.comment if body else None
    return _out(lifecycle.approve(session, rule_id, version, principal.subject, comment))


@router.post(_VERSION + "/reject")
def reject(
    rule_id: RuleId, version: Version, body: Comment, principal: Approver, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(lifecycle.reject(session, rule_id, version, principal.subject, body.comment))


@router.post(_VERSION + "/pause")
def pause(
    rule_id: RuleId, version: Version, body: Reason, principal: Pauser, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(lifecycle.pause(session, rule_id, version, principal.subject, body.reason))


@router.post(_VERSION + "/resume")
def resume(
    rule_id: RuleId, version: Version, principal: Approver, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(lifecycle.resume(session, rule_id, version, principal.subject))


@router.post(_VERSION + "/retire")
def retire(
    rule_id: RuleId, version: Version, body: Reason, principal: Approver, session: SessionDep
) -> Envelope[RuleVersionOut]:
    return _out(lifecycle.retire(session, rule_id, version, principal.subject, body.reason))


@router.get("/features")
def list_features(principal: Reader) -> Envelope[list[FeatureOut]]:
    """The only names a rule expression may reference, with the operators each accepts."""
    features = [
        FeatureOut(
            path=feature.path,
            type=feature.type.value,
            description=feature.description,
            operators=sorted(op.value for op in ALLOWED_OPS[feature.type]),
        )
        for feature in CATALOGUE.values()
    ]
    return Envelope(data=features)
