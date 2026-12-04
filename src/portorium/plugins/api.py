from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response

from portorium.auth.dependencies import require
from portorium.auth.permissions import Permission
from portorium.auth.principal import Principal
from portorium.context import ContextDep
from portorium.db import SessionDep
from portorium.envelope import Envelope
from portorium.plugins import service
from portorium.plugins.contract import PluginManifest
from portorium.plugins.service import HealthOut, PluginOut, TokenOut
from portorium.schemas import Reason

router = APIRouter(prefix="/v1/plugins", tags=["plugins"])

Reader = Annotated[Principal, Depends(require(Permission.PLUGINS_READ))]
Manager = Annotated[Principal, Depends(require(Permission.PLUGINS_MANAGE))]
User = Annotated[Principal, Depends(require(Permission.PLUGINS_USE))]
PluginIdPath = Annotated[str, Path(min_length=1, max_length=63)]


def _out(plugin: object) -> Envelope[PluginOut]:
    return Envelope(data=PluginOut.model_validate(plugin))


@router.post("", status_code=201)
def register_plugin(
    manifest: PluginManifest, principal: Manager, session: SessionDep, context: ContextDep
) -> Envelope[PluginOut]:
    return _out(service.register(session, manifest, principal.subject, context.settings))


@router.get("")
def list_plugins(principal: Reader, session: SessionDep) -> Envelope[list[PluginOut]]:
    plugins = service.list_plugins(session)
    return Envelope(data=[PluginOut.model_validate(plugin) for plugin in plugins])


@router.get("/{plugin_id}")
def get_plugin(
    plugin_id: PluginIdPath, principal: Reader, session: SessionDep
) -> Envelope[PluginOut]:
    return _out(service.get_plugin(session, plugin_id))


@router.put("/{plugin_id}")
def replace_manifest(
    plugin_id: PluginIdPath,
    manifest: PluginManifest,
    principal: Manager,
    session: SessionDep,
    context: ContextDep,
) -> Envelope[PluginOut]:
    plugin = service.replace_manifest(
        session, plugin_id, manifest, principal.subject, context.settings
    )
    return _out(plugin)


@router.post("/{plugin_id}/enable")
def enable_plugin(
    plugin_id: PluginIdPath, body: Reason, principal: Manager, session: SessionDep
) -> Envelope[PluginOut]:
    return _out(service.set_enabled(session, plugin_id, True, principal.subject, body.reason))


@router.post("/{plugin_id}/disable")
def disable_plugin(
    plugin_id: PluginIdPath, body: Reason, principal: Manager, session: SessionDep
) -> Envelope[PluginOut]:
    return _out(service.set_enabled(session, plugin_id, False, principal.subject, body.reason))


@router.get("/{plugin_id}/health")
def plugin_health(
    plugin_id: PluginIdPath, principal: Reader, session: SessionDep, context: ContextDep
) -> Envelope[HealthOut]:
    plugin = service.get_plugin(session, plugin_id)
    return Envelope(data=service.check_health(plugin, context.http, context.settings))


@router.post("/{plugin_id}/token")
def issue_token(
    plugin_id: PluginIdPath,
    principal: User,
    session: SessionDep,
    context: ContextDep,
    response: Response,
) -> Envelope[TokenOut]:
    """A short-lived, read-only token the caller hands to the plugin."""
    issued = service.issue_delegated_token(
        session, plugin_id, principal, context.keys, context.settings
    )
    response.headers["Cache-Control"] = "no-store"
    return Envelope(data=TokenOut(token=issued.token, expires_at=issued.expires_at))
