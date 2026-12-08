"""Taxonomy versions: drafted by one administrator, put into effect by another."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.service import digest
from portorium.db import utcnow
from portorium.errors import Conflict, NotFound, SeparationOfDuties
from portorium.outcomes.taxonomy import TaxonomyDocument
from portorium.outcomes.taxonomy_orm import TaxonomyVersion

ENTITY = "taxonomy"
DRAFT, ACTIVE, SUPERSEDED, REJECTED = "draft", "active", "superseded", "rejected"


class TaxonomyVersionOut(BaseModel):
    version: int
    document: dict[str, Any]
    document_sha256: str
    """The hash its audit entries carry, so a reader can match the two."""
    status: str
    created_by: str
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_comment: str | None


def version_of(taxonomy: TaxonomyVersion) -> TaxonomyVersionOut:
    return TaxonomyVersionOut(
        version=taxonomy.version,
        document=taxonomy.document,
        document_sha256=digest(taxonomy.document),
        status=taxonomy.status,
        created_by=taxonomy.created_by,
        created_at=taxonomy.created_at,
        reviewed_by=taxonomy.reviewed_by,
        reviewed_at=taxonomy.reviewed_at,
        review_comment=taxonomy.review_comment,
    )


class TaxonomySummaryOut(BaseModel):
    """A version without its document: what a listing needs, and the hash that names
    the exact document its audit entries are about."""

    version: int
    status: str
    created_by: str
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_comment: str | None
    document_sha256: str
    category_count: int
    type_count: int


def summary_of(taxonomy: TaxonomyVersion) -> TaxonomySummaryOut:
    document = taxonomy.document
    return TaxonomySummaryOut(
        version=taxonomy.version,
        status=taxonomy.status,
        created_by=taxonomy.created_by,
        created_at=taxonomy.created_at,
        reviewed_by=taxonomy.reviewed_by,
        reviewed_at=taxonomy.reviewed_at,
        review_comment=taxonomy.review_comment,
        document_sha256=digest(document),
        category_count=len(document["categories"]),
        type_count=len(document["types"]),
    )


def create_taxonomy(session: Session, document: TaxonomyDocument, actor: str) -> TaxonomyVersion:
    taxonomy = TaxonomyVersion(
        document=document.model_dump(mode="json"),
        status=DRAFT,
        created_by=actor,
        created_at=utcnow(),
    )
    session.add(taxonomy)
    session.flush()
    details = {"document_sha256": digest(taxonomy.document)}
    audit.append(session, actor, "taxonomy.created", ENTITY, str(taxonomy.version), details)
    return taxonomy


def get_taxonomy(session: Session, version: int, *, lock: bool = False) -> TaxonomyVersion:
    statement = select(TaxonomyVersion).where(TaxonomyVersion.version == version)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    taxonomy = session.execute(statement).scalar_one_or_none()
    if taxonomy is None:
        raise NotFound(f"Taxonomy version {version} does not exist.")
    return taxonomy


def active_taxonomy(session: Session) -> TaxonomyVersion | None:
    return session.execute(
        select(TaxonomyVersion).where(TaxonomyVersion.status == ACTIVE)
    ).scalar_one_or_none()


def list_taxonomies(session: Session, limit: int, offset: int) -> tuple[list[TaxonomyVersion], int]:
    total = session.execute(select(func.count()).select_from(TaxonomyVersion)).scalar_one()
    statement = select(TaxonomyVersion).order_by(TaxonomyVersion.version.desc())
    return list(session.execute(statement.limit(limit).offset(offset)).scalars()), total


def _draft(session: Session, version: int, verb: str) -> TaxonomyVersion:
    taxonomy = get_taxonomy(session, version, lock=True)
    if taxonomy.status != DRAFT:
        raise Conflict(f"Only a draft taxonomy can be {verb}; this one is {taxonomy.status}.")
    return taxonomy


def _review(taxonomy: TaxonomyVersion, status: str, actor: str, comment: str | None) -> None:
    taxonomy.status = status
    taxonomy.reviewed_by = actor
    taxonomy.reviewed_at = utcnow()
    taxonomy.review_comment = comment


def approve_taxonomy(
    session: Session, version: int, actor: str, comment: str | None
) -> TaxonomyVersion:
    taxonomy = _draft(session, version, "approved")
    if actor == taxonomy.created_by:
        raise SeparationOfDuties("A taxonomy cannot be approved by the person who wrote it.")
    previous = active_taxonomy(session)
    if previous is not None:
        # Flushed first so the single-active index never sees two active rows.
        previous.status = SUPERSEDED
        session.flush()
    _review(taxonomy, ACTIVE, actor, comment)
    details = {
        "supersedes": previous.version if previous else None,
        "comment": comment,
        "document_sha256": digest(taxonomy.document),
    }
    audit.append(session, actor, "taxonomy.approved", ENTITY, str(version), details)
    return taxonomy


def reject_taxonomy(session: Session, version: int, actor: str, comment: str) -> TaxonomyVersion:
    taxonomy = _draft(session, version, "rejected")
    _review(taxonomy, REJECTED, actor, comment)
    details = {"comment": comment, "document_sha256": digest(taxonomy.document)}
    audit.append(session, actor, "taxonomy.rejected", ENTITY, str(version), details)
    return taxonomy
