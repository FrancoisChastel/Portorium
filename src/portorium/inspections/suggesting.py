"""Ask the text-to-finding plugin about an inspection, and record the exchange in it (P9).

``POST /v1/inspections/{id}/suggest`` is a write like any other: only the owner of an ``open``
inspection, within their office, who has seen its last event. The core, never the client, calls
the plugin (ADR 0009):

1. it checks the caller may write, and finds the one enabled plugin that serves text to finding
   (``409 text_to_finding_unavailable`` or ``text_to_finding_ambiguous`` otherwise, and nothing is
   called or recorded), and that the officer has not asked too often this minute
   (``429 too_many_suggestions``, ``throttle``);
2. it builds the request from the inspection: the findings list it was opened with, the
   snapshot's lines and the reasons of the officer view (``suggestions``);
3. it ends the read transaction, so no database connection is held while the plugin answers, as
   for a decision, and calls the plugin with a service token. A request that would exceed the
   plugin's cap even with the declaration's first lines only is not sent, and is recorded as an
   ``error``, ``request_too_large``;
4. it checks the answer against that findings list and appends one ``suggestion_recorded`` event
   under the ``expected_sequence`` the client gave. A call that failed, or a plugin that could not
   be called, is recorded too, with its status and no candidates.

If the inspection changed while the plugin answered, the write is refused like any other
(``409 inspection_changed``) and that exchange is not recorded, although the officer's sentence
has left the core: a client must hold its own writes while a suggestion is pending.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session

from portorium.auth.principal import Principal
from portorium.errors import InspectionNotOpen, TooManySuggestions
from portorium.inspections import service
from portorium.inspections.commands import Context
from portorium.inspections.events import SuggestionRecorded
from portorium.inspections.instructing import covered, reasons_of
from portorium.inspections.state import InspectionState, Suggestion
from portorium.inspections.suggestions import checked_candidates, request_body
from portorium.inspections.throttle import PerMinute
from portorium.outcomes.taxonomy_service import get_taxonomy
from portorium.plugins.contract import PluginManifest
from portorium.plugins.service import (
    PluginUnusable,
    callable_manifest,
    stored_version,
    text_to_finding_plugin,
)
from portorium.plugins.suggest import SuggestionCall, ask_for_suggestions, fallback_of
from portorium.settings import Settings

REQUEST_TOO_LARGE = "request_too_large"
"""The request would exceed the plugin's cap even with the first lines only: it is not sent."""


@dataclass(frozen=True, slots=True)
class SuggestRuntime:
    """What a suggestion needs besides the database."""

    settings: Settings
    http: httpx.Client
    issue_service_token: Callable[[str], str]
    request_id: str
    limit: PerMinute


@dataclass(frozen=True, slots=True)
class Asked:
    text: str
    locale: str
    expected_sequence: int


@dataclass(frozen=True, slots=True)
class _Plugin:
    id: str
    version: str
    manifest: PluginManifest | None
    """``None`` when the stored plugin cannot be called: its manifest no longer validates, or
    its host has left the allowlist."""
    problem: str | None = None


def _plugin(session: Session, settings: Settings) -> _Plugin:
    plugin = text_to_finding_plugin(session)
    try:
        manifest = callable_manifest(plugin, settings)
    except PluginUnusable as unusable:
        return _Plugin(plugin.id, stored_version(plugin), None, unusable.reason)
    return _Plugin(plugin.id, manifest.version, manifest)


def _body(session: Session, loaded: service.Loaded, asked: Asked, request_id: str) -> bytes | None:
    state = loaded.state
    document = get_taxonomy(session, state.taxonomy_version).document
    row = loaded.row
    reasons = reasons_of(session, covered(session, row.declaration_id, row.declaration_version))
    return request_body(
        request_id,
        asked.text,
        asked.locale,
        (state.taxonomy_version, document),
        loaded.context.snapshot,
        reasons,
    )


def _call(plugin: _Plugin, body: bytes | None, runtime: SuggestRuntime) -> SuggestionCall:
    if plugin.manifest is None:
        return SuggestionCall("error", 0, error=plugin.problem)
    if body is None:
        return SuggestionCall("error", 0, error=REQUEST_TOO_LARGE)
    token = runtime.issue_service_token(plugin.id)
    return ask_for_suggestions(runtime.http, plugin.manifest, body, token)


def _recorded(
    state: InspectionState, context: Context, asked: Asked, plugin: _Plugin, call: SuggestionCall
) -> SuggestionRecorded:
    answer = call.answer
    candidates, dropped = (
        ([], [])
        if answer is None
        else checked_candidates(answer.candidates, context.snapshot, context.taxonomy)
    )
    fallback, detail = fallback_of(None if answer is None else answer.fallback_reason)
    return SuggestionRecorded(
        suggestion_id=f"S{len(state.suggestions) + 1}",
        text=asked.text,
        locale=asked.locale,
        plugin_id=plugin.id,
        plugin_version=plugin.version,
        source=None if answer is None else answer.source,
        model_version=None if answer is None else answer.model_version,
        fallback_reason=fallback,
        fallback_detail=detail,
        status=call.status,
        duration_ms=call.duration_ms,
        error=call.error,
        candidates=candidates,
        dropped=dropped,
    )


def suggest(
    session: Session,
    inspection_id: str,
    principal: Principal,
    asked: Asked,
    runtime: SuggestRuntime,
) -> tuple[service.Loaded, Suggestion]:
    """Ask the plugin, record the exchange, and return the inspection with the suggestion."""
    loaded = service.load(session, inspection_id, principal.office)
    service.ensure_writable(loaded.row, principal, asked.expected_sequence)
    if loaded.state.status != "open":
        status = loaded.state.status
        raise InspectionNotOpen(f"The inspection is {status}; resume it to write to it.")
    plugin = _plugin(session, runtime.settings)
    wait = runtime.limit.take(principal.subject)
    if wait is not None:
        raise TooManySuggestions(wait)
    body = _body(session, loaded, asked, runtime.request_id)
    # Nothing has been written yet: this only ends the read transaction, so no database
    # connection is held while the plugin answers.
    session.commit()
    call = _call(plugin, body, runtime)
    written = service.write(
        session,
        inspection_id,
        principal,
        asked.expected_sequence,
        lambda state, context: _recorded(state, context, asked, plugin, call),
    )
    return written, written.state.suggestions[-1]
