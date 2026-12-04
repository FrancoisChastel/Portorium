from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from portorium.audit import service
from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.db import SessionDep
from portorium.envelope import Envelope
from portorium.schemas import MAX_INT32

router = APIRouter(prefix="/v1/audit", tags=["audit"])

Reader = Annotated[Principal, Depends(require(Permission.AUDIT_READ))]
DEFAULT_LIMIT = 100
MAX_LIMIT = 500


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    occurred_at: datetime
    actor: str
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]
    prev_hash: str
    hash: str


class ChainStatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    valid: bool
    entries: int
    first_invalid_seq: int | None


@router.get("")
def list_entries(
    principal: Reader,
    session: SessionDep,
    entity_type: Annotated[str | None, Query(max_length=32)] = None,
    entity_id: Annotated[str | None, Query(max_length=128)] = None,
    after_seq: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
    limit: Annotated[int, Query(ge=1)] = DEFAULT_LIMIT,
) -> Envelope[list[AuditEntryOut]]:
    """Entries in ascending ``seq`` order.

    ``meta.next_after_seq`` is the cursor for the next page, or null on the last one.
    """
    limit = min(limit, MAX_LIMIT)
    entries = service.list_entries(session, entity_type, entity_id, after_seq, limit)
    full_page = len(entries) == limit
    return Envelope(
        data=[AuditEntryOut.model_validate(entry) for entry in entries],
        meta={"next_after_seq": entries[-1].seq if full_page else None},
    )


@router.get("/verify")
def verify_chain(principal: Reader, session: SessionDep) -> Envelope[ChainStatusOut]:
    """Recompute every hash from the first entry and report where the chain breaks, if it does."""
    return Envelope(data=ChainStatusOut.model_validate(service.verify(session)))
