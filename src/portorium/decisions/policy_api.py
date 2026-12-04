from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.db import SessionDep
from portorium.decisions import policy_service as service
from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_service import PolicyVersionOut
from portorium.envelope import Envelope, page_meta
from portorium.errors import NotFound
from portorium.schemas import MAX_INT32, Comment, OptionalComment, PositiveId

router = APIRouter(prefix="/v1/policies", tags=["policies"])

Reader = Annotated[Principal, Depends(require(Permission.POLICIES_READ))]
Writer = Annotated[Principal, Depends(require(Permission.POLICIES_WRITE))]
Approver = Annotated[Principal, Depends(require(Permission.POLICIES_APPROVE))]
Version = Annotated[PositiveId, Path()]


def _out(policy: object) -> Envelope[PolicyVersionOut]:
    return Envelope(data=PolicyVersionOut.model_validate(policy))


@router.post("", status_code=201)
def create_policy(
    document: PolicyDocument, principal: Writer, session: SessionDep
) -> Envelope[PolicyVersionOut]:
    return _out(service.create_policy(session, document, principal.subject))


@router.get("")
def list_policies(
    principal: Reader,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[PolicyVersionOut]]:
    policies, total = service.list_policies(session, limit, offset)
    return Envelope(
        data=[PolicyVersionOut.model_validate(policy) for policy in policies],
        meta=page_meta(total, limit, offset),
    )


@router.get("/active")
def get_active_policy(principal: Reader, session: SessionDep) -> Envelope[PolicyVersionOut]:
    policy = service.active_policy(session)
    if policy is None:
        raise NotFound("No policy is active.")
    return _out(policy)


@router.get("/{version}")
def get_policy(
    version: Version, principal: Reader, session: SessionDep
) -> Envelope[PolicyVersionOut]:
    return _out(service.get_policy(session, version))


@router.post("/{version}/approve")
def approve_policy(
    version: Version,
    principal: Approver,
    session: SessionDep,
    body: OptionalComment | None = None,
) -> Envelope[PolicyVersionOut]:
    comment = body.comment if body else None
    return _out(service.approve_policy(session, version, principal.subject, comment))


@router.post("/{version}/reject")
def reject_policy(
    version: Version, body: Comment, principal: Approver, session: SessionDep
) -> Envelope[PolicyVersionOut]:
    return _out(service.reject_policy(session, version, principal.subject, body.comment))
