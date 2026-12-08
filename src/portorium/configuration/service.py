"""Settings versions: drafted by one administrator, put into effect by another."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.service import digest
from portorium.configuration.coverage import (
    CoverageWarning,
    coverage_warnings,
    document_warnings,
)
from portorium.configuration.document import SettingsDocument
from portorium.configuration.orm import SettingsVersion
from portorium.db import utcnow
from portorium.decisions import policy_service
from portorium.errors import Conflict, NotFound, SeparationOfDuties

ENTITY = "settings"
DRAFT, ACTIVE, SUPERSEDED, REJECTED = "draft", "active", "superseded", "rejected"


class _Reviewed(BaseModel):
    version: int
    status: str
    created_by: str
    created_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_comment: str | None
    document_sha256: str
    """The hash its audit entries carry."""


class SettingsVersionOut(_Reviewed):
    document: dict[str, Any]


class ActiveSettingsOut(SettingsVersionOut):
    policy_version: int | None
    """The active policy the warnings were computed against. When none is active, the
    warnings are those the settings show on their own."""
    warnings: list[CoverageWarning]


class SettingsSummaryOut(_Reviewed):
    """A version without its document: what a listing needs."""

    enabled_languages: list[str]
    default_language: str
    report_language: str


def _review_fields(settings: SettingsVersion) -> dict[str, Any]:
    return {
        "version": settings.version,
        "status": settings.status,
        "created_by": settings.created_by,
        "created_at": settings.created_at,
        "reviewed_by": settings.reviewed_by,
        "reviewed_at": settings.reviewed_at,
        "review_comment": settings.review_comment,
        "document_sha256": digest(settings.document),
    }


def version_of(settings: SettingsVersion) -> SettingsVersionOut:
    return SettingsVersionOut(**_review_fields(settings), document=settings.document)


def summary_of(settings: SettingsVersion) -> SettingsSummaryOut:
    languages = settings.document["languages"]
    return SettingsSummaryOut(
        **_review_fields(settings),
        enabled_languages=languages["enabled"],
        default_language=languages["default"],
        report_language=settings.document["report_language"],
    )


def active_view(session: Session) -> ActiveSettingsOut:
    """The active settings, with where they and the active policy do not cover each other."""
    settings = active_version(session)
    if settings is None:
        raise NotFound("No settings are active.")
    document = SettingsDocument.model_validate(settings.document)
    policy = policy_service.active_policy(session)
    policy_version: int | None = None
    warnings = document_warnings(document)
    if policy is not None:
        policy_version = policy.version
        warnings = coverage_warnings(document, policy_service.document_of(policy))
    return ActiveSettingsOut(
        **_review_fields(settings),
        document=settings.document,
        policy_version=policy_version,
        warnings=warnings,
    )


def create_version(session: Session, document: SettingsDocument, actor: str) -> SettingsVersion:
    settings = SettingsVersion(
        document=document.model_dump(mode="json"),
        status=DRAFT,
        created_by=actor,
        created_at=utcnow(),
    )
    session.add(settings)
    session.flush()
    details = {"document_sha256": digest(settings.document)}
    audit.append(session, actor, "settings.created", ENTITY, str(settings.version), details)
    return settings


def get_version(session: Session, version: int, *, lock: bool = False) -> SettingsVersion:
    statement = select(SettingsVersion).where(SettingsVersion.version == version)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    settings = session.execute(statement).scalar_one_or_none()
    if settings is None:
        raise NotFound(f"Settings version {version} does not exist.")
    return settings


def active_version(session: Session) -> SettingsVersion | None:
    return session.execute(
        select(SettingsVersion).where(SettingsVersion.status == ACTIVE)
    ).scalar_one_or_none()


def list_versions(session: Session, limit: int, offset: int) -> tuple[list[SettingsVersion], int]:
    total = session.execute(select(func.count()).select_from(SettingsVersion)).scalar_one()
    statement = select(SettingsVersion).order_by(SettingsVersion.version.desc())
    return list(session.execute(statement.limit(limit).offset(offset)).scalars()), total


def _draft(session: Session, version: int, verb: str) -> SettingsVersion:
    settings = get_version(session, version, lock=True)
    if settings.status != DRAFT:
        raise Conflict(f"Only draft settings can be {verb}; this version is {settings.status}.")
    return settings


def _review(settings: SettingsVersion, status: str, actor: str, comment: str | None) -> None:
    settings.status = status
    settings.reviewed_by = actor
    settings.reviewed_at = utcnow()
    settings.review_comment = comment


def approve_version(
    session: Session, version: int, actor: str, comment: str | None
) -> SettingsVersion:
    settings = _draft(session, version, "approved")
    if actor == settings.created_by:
        raise SeparationOfDuties("Settings cannot be approved by the person who wrote them.")
    previous = active_version(session)
    if previous is not None:
        # Flushed first so the single-active index never sees two active rows.
        previous.status = SUPERSEDED
        session.flush()
    _review(settings, ACTIVE, actor, comment)
    details = {
        "supersedes": previous.version if previous else None,
        "comment": comment,
        "document_sha256": digest(settings.document),
    }
    audit.append(session, actor, "settings.approved", ENTITY, str(version), details)
    return settings


def reject_version(session: Session, version: int, actor: str, comment: str) -> SettingsVersion:
    settings = _draft(session, version, "rejected")
    _review(settings, REJECTED, actor, comment)
    details = {"comment": comment, "document_sha256": digest(settings.document)}
    audit.append(session, actor, "settings.rejected", ENTITY, str(version), details)
    return settings
