from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.configuration import service
from portorium.configuration.document import SettingsDocument
from portorium.configuration.orm import SettingsVersion
from portorium.configuration.service import (
    ActiveSettingsOut,
    SettingsSummaryOut,
    SettingsVersionOut,
)
from portorium.db import SessionDep
from portorium.envelope import Envelope, page_meta
from portorium.schemas import MAX_INT32, Comment, OptionalComment, PositiveId

router = APIRouter(prefix="/v1/settings", tags=["settings"])

Reader = Annotated[Principal, Depends(require(Permission.SETTINGS_READ))]
Manager = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
Approver = Annotated[Principal, Depends(require(Permission.SETTINGS_APPROVE))]
Version = Annotated[PositiveId, Path()]


def _out(settings: SettingsVersion) -> Envelope[SettingsVersionOut]:
    return Envelope(data=service.version_of(settings))


@router.post("", status_code=201)
def create_settings(
    document: SettingsDocument, principal: Manager, session: SessionDep
) -> Envelope[SettingsVersionOut]:
    return _out(service.create_version(session, document, principal.subject))


@router.get("")
def list_settings(
    principal: Reader,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_INT32)] = 0,
) -> Envelope[list[SettingsSummaryOut]]:
    """Newest first, without documents; read one version for its document."""
    versions, total = service.list_versions(session, limit, offset)
    return Envelope(
        data=[service.summary_of(settings) for settings in versions],
        meta=page_meta(total, limit, offset),
    )


@router.get("/active")
def get_active_settings(principal: Reader, session: SessionDep) -> Envelope[ActiveSettingsOut]:
    """With the gaps between these settings and the active policy, as warnings."""
    return Envelope(data=service.active_view(session))


@router.get("/{version}")
def get_settings(
    version: Version, principal: Reader, session: SessionDep
) -> Envelope[SettingsVersionOut]:
    return _out(service.get_version(session, version))


@router.post("/{version}/approve")
def approve_settings(
    version: Version,
    principal: Approver,
    session: SessionDep,
    body: OptionalComment | None = None,
) -> Envelope[SettingsVersionOut]:
    comment = body.comment if body else None
    return _out(service.approve_version(session, version, principal.subject, comment))


@router.post("/{version}/reject")
def reject_settings(
    version: Version, body: Comment, principal: Approver, session: SessionDep
) -> Envelope[SettingsVersionOut]:
    return _out(service.reject_version(session, version, principal.subject, body.comment))
