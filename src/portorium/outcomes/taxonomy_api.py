from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.db import SessionDep
from portorium.envelope import Envelope, page_meta
from portorium.errors import NotFound
from portorium.outcomes import taxonomy_service as service
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_orm import TaxonomyVersion
from portorium.outcomes.taxonomy_service import TaxonomySummaryOut, TaxonomyVersionOut
from portorium.schemas import MAX_INT32, Comment, OptionalComment, PositiveId

router = APIRouter(prefix="/v1/taxonomies", tags=["taxonomies"])

Reader = Annotated[Principal, Depends(require(Permission.OUTCOMES_READ))]
Writer = Annotated[Principal, Depends(require(Permission.TAXONOMY_WRITE))]
Approver = Annotated[Principal, Depends(require(Permission.TAXONOMY_APPROVE))]
Version = Annotated[PositiveId, Path()]


def _out(taxonomy: TaxonomyVersion) -> Envelope[TaxonomyVersionOut]:
    return Envelope(data=service.version_of(taxonomy))


@router.post("", status_code=201)
def create_taxonomy(
    document: TaxonomyDocument, principal: Writer, session: SessionDep
) -> Envelope[TaxonomyVersionOut]:
    return _out(service.create_taxonomy(session, document, principal.subject))


@router.get("")
def list_taxonomies(
    principal: Reader,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[TaxonomySummaryOut]]:
    """Newest first, without documents; read one version for its document."""
    taxonomies, total = service.list_taxonomies(session, limit, offset)
    return Envelope(
        data=[service.summary_of(taxonomy) for taxonomy in taxonomies],
        meta=page_meta(total, limit, offset),
    )


@router.get("/active")
def get_active_taxonomy(principal: Reader, session: SessionDep) -> Envelope[TaxonomyVersionOut]:
    taxonomy = service.active_taxonomy(session)
    if taxonomy is None:
        raise NotFound("No taxonomy is active.")
    return _out(taxonomy)


@router.get("/{version}")
def get_taxonomy(
    version: Version, principal: Reader, session: SessionDep
) -> Envelope[TaxonomyVersionOut]:
    return _out(service.get_taxonomy(session, version))


@router.post("/{version}/approve")
def approve_taxonomy(
    version: Version,
    principal: Approver,
    session: SessionDep,
    body: OptionalComment | None = None,
) -> Envelope[TaxonomyVersionOut]:
    comment = body.comment if body else None
    return _out(service.approve_taxonomy(session, version, principal.subject, comment))


@router.post("/{version}/reject")
def reject_taxonomy(
    version: Version, body: Comment, principal: Approver, session: SessionDep
) -> Envelope[TaxonomyVersionOut]:
    return _out(service.reject_taxonomy(session, version, principal.subject, body.comment))
