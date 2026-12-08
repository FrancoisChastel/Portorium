from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.orm import Session

from portorium.auth.dependencies import require
from portorium.auth.keys import SERVICE_SUBJECT
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.context import AppContext, ContextDep
from portorium.db import SessionDep
from portorium.decisions import service
from portorium.decisions.orm import Decision
from portorium.decisions.service import (
    DecisionInstruction,
    DecisionOut,
    DecisionRuntime,
    DecisionSummary,
)
from portorium.decisions.verification import VerificationOut, verify_decision
from portorium.declarations.models import Declaration, Identifier
from portorium.envelope import Envelope
from portorium.plugins.client import SERVICE_TOKEN_TTL_SECONDS

router = APIRouter(prefix="/v1/decisions", tags=["decisions"])

Creator = Annotated[Principal, Depends(require(Permission.DECISIONS_CREATE))]
Reader = Annotated[Principal, Depends(require(Permission.DECISIONS_READ))]
Verifier = Annotated[Principal, Depends(require(Permission.DECISIONS_VERIFY))]
DecisionId = Annotated[str, Path(min_length=1, max_length=36)]
MAX_LIST = 100


def _runtime(context: AppContext, request: Request) -> DecisionRuntime:
    keys = context.keys
    return DecisionRuntime(
        settings=context.settings,
        http=context.http,
        issue_service_token=lambda plugin_id: (
            keys.issue_token(SERVICE_SUBJECT, plugin_id, [], SERVICE_TOKEN_TTL_SECONDS).token
        ),
        request_id=request.state.request_id,
    )


DecisionView = DecisionInstruction | DecisionOut | DecisionSummary


def _view(session: Session, decision: Decision, principal: Principal) -> DecisionView:
    """Officers get the officer view whatever other roles they hold, so no decision route shows
    an officer the random draw (ADR 0013). How a decision was reached is shown only to callers
    allowed to inspect it; anyone else gets the outcome."""
    if principal.has(Permission.DECISIONS_INSTRUCT):
        return service.instruction(session, decision)
    if principal.has(Permission.DECISIONS_INSPECT):
        return DecisionOut.model_validate(decision)
    return DecisionSummary.model_validate(decision)


@router.post("", status_code=201, responses={200: {"description": "Already decided"}})
def create_decision(
    declaration: Declaration,
    principal: Creator,
    session: SessionDep,
    context: ContextDep,
    request: Request,
    response: Response,
) -> Envelope[DecisionView]:
    """Decide a declaration version. Sending the same version again returns the stored decision."""
    decision, created = service.create_decision(
        session, declaration, principal.subject, _runtime(context, request)
    )
    if not created:
        response.status_code = 200
    return Envelope(data=_view(session, decision, principal))


@router.get("")
def list_decisions(
    declaration_id: Annotated[Identifier, Query()],
    principal: Reader,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST)] = MAX_LIST,
) -> Envelope[list[DecisionView]]:
    """Every version's decision for one declaration, newest version first."""
    decisions = service.list_for_declaration(session, declaration_id, limit)
    return Envelope(data=[_view(session, decision, principal) for decision in decisions])


@router.get("/{decision_id}")
def get_decision(
    decision_id: DecisionId, principal: Reader, session: SessionDep
) -> Envelope[DecisionView]:
    decision = service.get_decision(session, decision_id)
    return Envelope(data=_view(session, decision, principal))


@router.post("/{decision_id}/verify")
def verify(
    decision_id: DecisionId, principal: Verifier, session: SessionDep, context: ContextDep
) -> Envelope[VerificationOut]:
    decision = service.get_decision(session, decision_id)
    settings = context.settings
    outcome = verify_decision(
        session, decision, settings.sampling_seed_bytes, settings.sampling_seed_id
    )
    return Envelope(data=outcome)
