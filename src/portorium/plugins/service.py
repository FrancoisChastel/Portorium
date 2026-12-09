"""The plugin registry, plugin health and the tokens users delegate to plugins."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.service import digest
from portorium.auth.keys import IssuedToken, PlatformKeys
from portorium.auth.principal import Principal
from portorium.db import utcnow
from portorium.errors import (
    Conflict,
    Forbidden,
    InvalidRequest,
    NotFound,
    TextToFindingAmbiguous,
    TextToFindingUnavailable,
)
from portorium.plugins.client import PluginCall, plugin_url
from portorium.plugins.contract import Capability, PluginKind, PluginManifest
from portorium.plugins.orm import Plugin
from portorium.settings import Settings

ENTITY = "plugin"


class PluginOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    manifest: dict[str, Any]
    enabled: bool
    registered_by: str
    registered_at: datetime
    updated_at: datetime


class HealthOut(BaseModel):
    status: Literal["up", "down"]
    detail: str


class TokenOut(BaseModel):
    token: str
    expires_at: datetime


class PluginUnusable(Exception):
    """The stored record no longer describes something the core may call."""

    def __init__(self, reason: Literal["invalid_manifest", "address_not_allowed"]) -> None:
        super().__init__(reason)
        self.reason = reason


def ensure_address_allowed(manifest: PluginManifest, settings: Settings) -> None:
    """Refuse a ``base_url`` the core must not call.

    The core sends declarations and signed tokens to this address, so in
    production it has to be on the operator's allowlist and reached over TLS.
    """
    url = manifest.base_url
    if url.username or url.password or url.query or url.fragment:
        raise InvalidRequest("base_url must not contain credentials, a query string or a fragment.")
    production = settings.env == "production"
    if production and url.scheme != "https":
        raise InvalidRequest("In production a plugin base_url must use https.")
    host = (url.host or "").lower()
    if settings.plugin_allowed_hosts:
        if host not in settings.plugin_allowed_hosts:
            raise InvalidRequest("The base_url host is not in PORTORIUM_PLUGIN_ALLOWED_HOSTS.")
    elif production:
        raise InvalidRequest(
            "No plugin can be registered until PORTORIUM_PLUGIN_ALLOWED_HOSTS lists its host."
        )


def manifest_of(plugin: Plugin) -> PluginManifest:
    return PluginManifest.model_validate(plugin.manifest)


def callable_manifest(plugin: Plugin, settings: Settings) -> PluginManifest:
    """The manifest, provided it still validates and its address is still allowed.

    Both were checked at registration, but the contract, the allowlist and
    the stored row can all change afterwards; the check that matters is the
    one made just before a call.
    """
    try:
        manifest = manifest_of(plugin)
    except ValidationError:
        raise PluginUnusable("invalid_manifest") from None
    try:
        ensure_address_allowed(manifest, settings)
    except InvalidRequest:
        raise PluginUnusable("address_not_allowed") from None
    return manifest


def _stored(plugin: Plugin, key: str) -> object:
    """A value read from the stored manifest without trusting its shape."""
    return plugin.manifest.get(key) if isinstance(plugin.manifest, dict) else None


def is_enabled_assistant(plugin: Plugin | None) -> bool:
    """Whether a delegated token naming this plugin as audience is acceptable."""
    return (
        plugin is not None
        and plugin.enabled
        and _stored(plugin, "kind") == PluginKind.ASSISTANT.value
    )


def get_plugin(session: Session, plugin_id: str, *, lock: bool = False) -> Plugin:
    statement = select(Plugin).where(Plugin.id == plugin_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    plugin = session.execute(statement).scalar_one_or_none()
    if plugin is None:
        raise NotFound(f"Plugin {plugin_id} is not registered.")
    return plugin


def list_plugins(session: Session) -> list[Plugin]:
    return list(session.execute(select(Plugin).order_by(Plugin.id)).scalars())


_NOT_SIGNAL_PROVIDERS = frozenset({PluginKind.ASSISTANT.value, PluginKind.CONNECTOR.value})


def stored_version(plugin: Plugin) -> str:
    """The version the stored manifest gives, read without trusting its shape."""
    return str(_stored(plugin, "version") or "unknown")[:64]


def _skipped_call(plugin: Plugin, unusable: PluginUnusable) -> PluginCall:
    return PluginCall(
        plugin_id=plugin.id,
        plugin_version=stored_version(plugin),
        status="error",
        duration_ms=0,
        error=unusable.reason,
    )


def signal_providers(
    session: Session, settings: Settings
) -> tuple[list[PluginManifest], list[PluginCall]]:
    """The enabled signal providers that can be called, and a record for each that cannot.

    An unusable plugin is skipped, never an error: its record on the
    decision shows that it was expected and why it did not contribute.
    """
    callable_now: list[PluginManifest] = []
    skipped: list[PluginCall] = []
    plugins = session.execute(
        select(Plugin).where(Plugin.enabled.is_(True)).order_by(Plugin.id)
    ).scalars()
    for plugin in plugins:
        if _stored(plugin, "kind") in _NOT_SIGNAL_PROVIDERS:
            continue
        try:
            callable_now.append(callable_manifest(plugin, settings))
        except PluginUnusable as unusable:
            skipped.append(_skipped_call(plugin, unusable))
    return callable_now, skipped


def _serves(plugin: Plugin, capability: Capability) -> bool:
    capabilities = _stored(plugin, "capabilities")
    return isinstance(capabilities, list) and capability.value in capabilities


def text_to_finding_plugin(session: Session) -> Plugin:
    """The one enabled plugin that serves text to finding.

    Exactly one may: with none the answer is ``409 text_to_finding_unavailable``, and with
    several ``409 text_to_finding_ambiguous`` naming them, and none is called, so an officer's
    sentence never goes to a plugin an administrator did not choose for it.
    """
    enabled = session.execute(
        select(Plugin).where(Plugin.enabled.is_(True)).order_by(Plugin.id)
    ).scalars()
    serving = [plugin for plugin in enabled if _serves(plugin, Capability.TEXT_TO_FINDINGS)]
    if not serving:
        raise TextToFindingUnavailable("No enabled plugin serves text to finding.")
    if len(serving) > 1:
        raise TextToFindingAmbiguous(
            "Several enabled plugins serve text to finding; disable all but one.",
            details={"plugin_ids": [plugin.id for plugin in serving]},
        )
    return serving[0]


def manifest_sha256(manifest: PluginManifest) -> str:
    return digest(manifest.model_dump(mode="json"))


def _summary(manifest: PluginManifest) -> dict[str, Any]:
    return {
        "version": manifest.version,
        "kind": manifest.kind.value,
        "base_url": str(manifest.base_url),
        "signals": list(manifest.signals),
        "capabilities": [capability.value for capability in manifest.capabilities],
        "timeout_ms": manifest.timeout_ms,
        "manifest_sha256": manifest_sha256(manifest),
    }


def register(session: Session, manifest: PluginManifest, actor: str, settings: Settings) -> Plugin:
    """Add a plugin. It stays disabled until an administrator enables it."""
    ensure_address_allowed(manifest, settings)
    if session.get(Plugin, manifest.id) is not None:
        raise Conflict(f"Plugin {manifest.id} is already registered.")
    now = utcnow()
    plugin = Plugin(
        id=manifest.id,
        manifest=manifest.model_dump(mode="json"),
        enabled=False,
        registered_by=actor,
        registered_at=now,
        updated_at=now,
    )
    session.add(plugin)
    audit.append(session, actor, "plugin.registered", ENTITY, manifest.id, _summary(manifest))
    return plugin


def replace_manifest(
    session: Session, plugin_id: str, manifest: PluginManifest, actor: str, settings: Settings
) -> Plugin:
    if manifest.id != plugin_id:
        raise InvalidRequest("The manifest id must match the plugin being replaced.")
    ensure_address_allowed(manifest, settings)
    plugin = get_plugin(session, plugin_id, lock=True)
    was_enabled = plugin.enabled
    plugin.manifest = manifest.model_dump(mode="json")
    # What was enabled was the previous manifest. The new one may point
    # somewhere else, so it has to be enabled again, with a reason.
    plugin.enabled = False
    plugin.updated_at = utcnow()
    details = {**_summary(manifest), "was_enabled": was_enabled}
    audit.append(session, actor, "plugin.updated", ENTITY, plugin_id, details)
    return plugin


def set_enabled(session: Session, plugin_id: str, enabled: bool, actor: str, reason: str) -> Plugin:
    plugin = get_plugin(session, plugin_id, lock=True)
    if plugin.enabled == enabled:
        raise Conflict(f"Plugin {plugin_id} is already {'enabled' if enabled else 'disabled'}.")
    plugin.enabled = enabled
    plugin.updated_at = utcnow()
    action = "plugin.enabled" if enabled else "plugin.disabled"
    audit.append(session, actor, action, ENTITY, plugin_id, {"reason": reason})
    return plugin


def check_health(plugin: Plugin, http: httpx.Client, settings: Settings) -> HealthOut:
    """Probe the plugin. Only the status code is reported, never what it answered."""
    try:
        manifest = callable_manifest(plugin, settings)
    except PluginUnusable as unusable:
        return HealthOut(status="down", detail=unusable.reason.replace("_", " "))
    url = plugin_url(manifest, manifest.health_path)
    try:
        with http.stream(
            "GET", url, timeout=manifest.timeout_ms / 1000, follow_redirects=False
        ) as response:
            status = "up" if response.is_success else "down"
            return HealthOut(status=status, detail=f"HTTP {response.status_code}")
    except httpx.TimeoutException:
        return HealthOut(status="down", detail="timeout")
    except httpx.HTTPError:
        return HealthOut(status="down", detail="unreachable")


def issue_delegated_token(
    session: Session,
    plugin_id: str,
    principal: Principal,
    keys: PlatformKeys,
    settings: Settings,
) -> IssuedToken:
    """Sign a token that lets an assistant act for the caller, read-only.

    A caller that is itself a plugin acting for a user cannot obtain one:
    delegation does not chain.
    """
    if principal.delegated_plugin is not None:
        raise Forbidden("A delegated token cannot be used to obtain another token.")
    plugin = get_plugin(session, plugin_id)
    if not plugin.enabled:
        raise Conflict(f"Plugin {plugin_id} is disabled.")
    try:
        manifest = callable_manifest(plugin, settings)
    except PluginUnusable as unusable:
        reason = unusable.reason.replace("_", " ")
        raise Conflict(f"Plugin {plugin_id} cannot be used: {reason}.") from None
    if manifest.kind is not PluginKind.ASSISTANT:
        # A signal provider is called by the core and has no use for a user's token.
        raise Conflict("Tokens are delegated to assistants only.")
    ttl = settings.plugin_token_ttl_seconds
    issued = keys.issue_token(
        principal.subject, plugin_id, sorted(principal.roles), ttl, office=principal.office
    )
    details = {"jti": issued.jti, "expires_at": issued.expires_at.isoformat()}
    audit.append(session, principal.subject, "plugin.token_issued", ENTITY, plugin_id, details)
    return issued
