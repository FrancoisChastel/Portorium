"""Declarations over HTTP: read one, and find them by the start of their identifier.

Both need ``decisions:read`` and give each caller what their roles allow: the decision views of
``docs/architecture.md`` ("Who sees what"), where inspections stand only with ``outcomes:read``,
and only their own office's declarations to a token that names an office. See
``docs/architecture.md`` ("Reading declarations").
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal, scoped_office
from portorium.db import SessionDep
from portorium.decisions.views import view_kind
from portorium.declarations import service
from portorium.declarations.models import Identifier
from portorium.declarations.reads import Search
from portorium.declarations.views import DeclarationOut, DeclarationSummary
from portorium.envelope import Envelope, page_meta
from portorium.errors import Forbidden
from portorium.schemas import MAX_INT32

router = APIRouter(prefix="/v1/declarations", tags=["declarations"])

Reader = Annotated[Principal, Depends(require(Permission.DECISIONS_READ))]
MAX_PAGE = 50


@router.get("")
def search_declarations(
    q: Annotated[Identifier, Query(description="The start of the identifier, in any case.")],
    principal: Reader,
    session: SessionDep,
    office: Annotated[Identifier | None, Query()] = None,
    importer: Annotated[Identifier | None, Query(description="The importer's identifier.")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 20,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[DeclarationSummary]]:
    """Declarations whose identifier starts with ``q``, by identifier, one each with its latest
    version. Without reasons or any count of them: the results add nothing to tell a declaration
    with reasons from one without; what ADR 0013 accepts an attentive officer can infer from a
    declaration itself stays so. Listing an importer's declarations needs the full view of
    decisions: an officer chooses what to inspect by "start next", not by trader."""
    if importer is not None and view_kind(principal) != "full":
        raise Forbidden("Only a caller with the full view of decisions may filter by importer.")
    asked = Search(q, scoped_office(principal, office), importer, limit, offset)
    found, total = service.search(session, asked, principal)
    return Envelope(data=found, meta=page_meta(total, limit, offset))


@router.get("/{declaration_id:path}")
def get_declaration(
    declaration_id: Annotated[Identifier, Path()], principal: Reader, session: SessionDep
) -> Envelope[DeclarationOut]:
    """The latest snapshot, every version's decision in the caller's view, what an inspection
    of it follows and where that inspection stands. Identifiers may hold ``/``."""
    return Envelope(data=service.read(session, declaration_id, principal))
