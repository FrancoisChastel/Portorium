"""Ask signal providers to score a declaration.

A plugin is someone else's service on the other side of a network, so every
way it can misbehave (slow, down, wrong answer, enormous answer, redirect)
ends in a call record, never in an exception: a decision is always made,
with or without that plugin's signals.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any, Literal

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    model_serializer,
)

from portorium.declarations.models import Declaration
from portorium.plugins.contract import (
    SIGNALS_PATH,
    PluginKind,
    PluginManifest,
    ProposedFinding,
    SignalRequest,
    SignalResponse,
    checked_proposals,
)

logger = logging.getLogger(__name__)

MAX_PARALLEL_CALLS = 8
MAX_RESPONSE_BYTES = 1_000_000
SERVICE_TOKEN_TTL_SECONDS = 60
_CONTRACT_ERROR = "The response did not match the signal contract."

CallStatus = Literal["ok", "timeout", "error", "invalid_response"]


class PluginCall(BaseModel):
    """What happened when one plugin was asked; stored with the decision."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    plugin_id: str
    plugin_version: str
    status: CallStatus
    duration_ms: int
    model_version: str | None = None
    error: str | None = None
    dropped_signals: list[str] = Field(default_factory=list)
    """Signals the plugin returned without having declared them in its manifest."""
    proposed_findings: list[ProposedFinding] = Field(default_factory=list)
    """Findings the plugin proposed with its answer, for the inspection. Outside the decision
    result, so they play no part in replay; ``plugin_calls_sha256`` in the audit entry covers
    them. A record stored before they existed has none."""
    proposals_dropped: int = 0
    """Proposals that did not match the contract; the answer was kept without them."""
    proposals_problem: str | None = None

    @model_serializer(mode="wrap")
    def _without_empty_proposals(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A call without proposals is stored exactly as before proposals existed."""
        stored: dict[str, Any] = handler(self)
        for key, empty in _PROPOSAL_KEYS.items():
            if stored.get(key) == empty:
                stored.pop(key, None)
        return stored


_PROPOSAL_KEYS: dict[str, object] = {
    "proposed_findings": [],
    "proposals_dropped": 0,
    "proposals_problem": None,
}


class CallFailure(Exception):
    """A call that ended without a usable answer, with its status and what to record."""

    def __init__(self, status: CallStatus, error: str) -> None:
        super().__init__(error)
        self.status = status
        self.error = error


def plugin_url(manifest: PluginManifest, path: str) -> str:
    return str(manifest.base_url).rstrip("/") + path


def _read_capped(response: httpx.Response, deadline: float) -> bytes:
    """Read the body, giving up on one that is too large or too slow to arrive.

    A compressed body is refused before a byte of it is read: decoding
    could expand it to any size in a single step, before the cap is looked
    at. The request asked for ``identity``, so a conforming plugin never
    sends one.
    """
    if "content-encoding" in response.headers:
        raise CallFailure("invalid_response", "The response is compressed.")
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            raise CallFailure("invalid_response", "The response is too large.")
        if time.monotonic() > deadline:
            raise CallFailure("timeout", "The response took too long.")
        chunks.append(chunk)
    return b"".join(chunks)


def post(http: httpx.Client, manifest: PluginManifest, path: str, body: bytes, token: str) -> bytes:
    """POST ``body`` to ``path`` with ``token``, and the answer's body, or ``CallFailure``."""
    timeout = manifest.timeout_ms / 1000
    deadline = time.monotonic() + timeout
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    }
    url = plugin_url(manifest, path)
    try:
        # Redirects are refused: the token is meant for this plugin's address only.
        with http.stream(
            "POST", url, content=body, headers=headers, timeout=timeout, follow_redirects=False
        ) as response:
            if response.status_code != httpx.codes.OK:
                raise CallFailure("error", f"http_{response.status_code}")
            return _read_capped(response, deadline)
    except httpx.TimeoutException:
        raise CallFailure("timeout", "The plugin did not answer in time.") from None
    except httpx.HTTPError as error:
        raise CallFailure("error", type(error).__name__) from None


def _parse(manifest: PluginManifest, body: bytes) -> tuple[SignalResponse, list[str]]:
    try:
        answer = SignalResponse.model_validate_json(body)
    except ValidationError:
        raise CallFailure("invalid_response", _CONTRACT_ERROR) from None
    names = [signal.name for signal in answer.signals]
    if len(names) != len(set(names)):
        raise CallFailure("invalid_response", "The response repeats a signal name.")
    return answer, sorted(set(names) - set(manifest.signals))


def _call(
    http: httpx.Client, manifest: PluginManifest, body: bytes, token: str
) -> tuple[dict[str, float], PluginCall]:
    started = time.perf_counter()

    def record(status: CallStatus, **fields: object) -> PluginCall:
        return PluginCall.model_validate(
            {
                "plugin_id": manifest.id,
                "plugin_version": manifest.version,
                "status": status,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                **fields,
            }
        )

    try:
        answer, dropped = _parse(manifest, post(http, manifest, SIGNALS_PATH, body, token))
    except CallFailure as failure:
        return {}, record(failure.status, error=failure.error)
    except Exception as error:
        # Whatever went wrong belongs to this plugin's call, not to the decision.
        logger.warning(
            "plugin_call_failed", extra={"plugin_id": manifest.id, "reason": type(error).__name__}
        )
        return {}, record("error", error=type(error).__name__)
    signals = {
        f"{manifest.id}.{signal.name}": signal.score
        for signal in answer.signals
        if signal.name in manifest.signals
    }
    proposals = checked_proposals(answer.proposed_findings)
    return signals, record(
        "ok",
        model_version=answer.model_version,
        dropped_signals=dropped,
        proposed_findings=proposals.kept,
        proposals_dropped=proposals.dropped,
        proposals_problem=proposals.problem,
    )


def _timed_out(manifest: PluginManifest, started: float) -> tuple[dict[str, float], PluginCall]:
    call = PluginCall(
        plugin_id=manifest.id,
        plugin_version=manifest.version,
        status="timeout",
        duration_ms=int((time.monotonic() - started) * 1000),
        error="The plugin did not answer in time.",
    )
    return {}, call


def _within_deadline(
    future: Future[tuple[dict[str, float], PluginCall]], manifest: PluginManifest, started: float
) -> tuple[dict[str, float], PluginCall]:
    """Wait for one call, but never past the plugin's ``timeout_ms`` counted from ``started``.

    The HTTP client's own timeouts apply to each read separately, so a
    plugin that keeps sending a few bytes could hold a call open far longer;
    this is what makes ``timeout_ms`` the most a decision waits.
    """
    remaining = started + manifest.timeout_ms / 1000 - time.monotonic()
    try:
        return future.result(timeout=max(remaining, 0.0))
    except FutureTimeout:
        return _timed_out(manifest, started)


def fetch_signals(
    plugins: Sequence[PluginManifest],
    declaration: Declaration,
    request_id: str,
    issue_service_token: Callable[[str], str],
    http: httpx.Client,
) -> tuple[dict[str, float], list[PluginCall]]:
    """Call every signal provider in ``plugins`` in parallel.

    Returns the merged scores, keyed ``<plugin id>.<signal name>``, and one
    call record per provider in the order given.
    """
    providers = [plugin for plugin in plugins if plugin.kind is PluginKind.SIGNAL_PROVIDER]
    if not providers:
        return {}, []
    request = SignalRequest(request_id=request_id, declaration=declaration)
    body = request.model_dump_json().encode("utf-8")
    tokens = [issue_service_token(provider.id) for provider in providers]
    pool = ThreadPoolExecutor(max_workers=min(len(providers), MAX_PARALLEL_CALLS))
    started = time.monotonic()
    try:
        futures = [
            pool.submit(_call, http, provider, body, token)
            for provider, token in zip(providers, tokens, strict=True)
        ]
        outcomes = [
            _within_deadline(future, provider, started)
            for future, provider in zip(futures, providers, strict=True)
        ]
    finally:
        # A call that is still running is abandoned, not awaited: its answer
        # could no longer be used, and waiting would break the deadline.
        pool.shutdown(wait=False, cancel_futures=True)
    merged = {name: score for signals, _ in outcomes for name, score in signals.items()}
    return merged, [call for _, call in outcomes]
