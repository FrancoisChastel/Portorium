"""The core asks the text-to-finding plugin for candidates: ``POST /v1/findings/suggest``.

Like a signal provider, the plugin is someone else's service: whatever it does (slow, down, a
wrong or enormous answer, a redirect) ends in a call record with a status, never an exception.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any

import httpx
import pytest

from portorium.plugins.contract import PluginManifest
from portorium.plugins.suggest import (
    SUGGEST_PATH,
    SuggestionCall,
    ask_for_suggestions,
    fallback_of,
)
from tests.support import manifest_payload

BODY = b'{"contract_version":"1","text":"two cartons short"}'
ANSWER: dict[str, Any] = {
    "contract_version": "1",
    "source": "heuristic",
    "model_version": "heuristic-2",
    "fallback_reason": "no_model_configured",
    "candidates": [
        {"type": "QTY.001", "confidence": 0.87, "matched_terms": ["short"], "prefill": {}}
    ],
}


def _manifest(**overrides: Any) -> PluginManifest:
    base = {
        "id": "text-to-finding",
        "kind": "assistant",
        "signals": [],
        "base_url": "http://text-to-finding.test",
        "capabilities": ["text_to_findings"],
        "timeout_ms": 1000,
    }
    return PluginManifest.model_validate(manifest_payload(**(base | overrides)))


def _ask(handler: Any, manifest: PluginManifest | None = None) -> SuggestionCall:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return ask_for_suggestions(http, manifest or _manifest(), BODY, "service-token")


def _json(body: Any, status: int = 200) -> Any:
    return lambda request: httpx.Response(status, json=body)


def test_the_request_goes_to_the_suggest_path_with_the_token_and_the_body() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=ANSWER)

    call = _ask(handler)

    (request,) = seen
    assert (request.method, request.url.path, SUGGEST_PATH) == (
        "POST",
        "/v1/findings/suggest",
        "/v1/findings/suggest",
    )
    assert request.headers["Authorization"] == "Bearer service-token"
    assert request.headers["Accept-Encoding"] == "identity"
    assert request.content == BODY
    assert set(request.extensions["timeout"].values()) == {1.0}
    assert (call.status, call.error) == ("ok", None)


def test_an_answer_is_read_and_its_unknown_fields_ignored() -> None:
    call = _ask(_json(ANSWER | {"debug": {"anything": True}, "latency_ms": 12}))

    assert call.answer is not None
    assert (call.answer.source, call.answer.model_version, call.answer.fallback_reason) == (
        "heuristic",
        "heuristic-2",
        "no_model_configured",
    )
    assert call.answer.candidates == ANSWER["candidates"]
    assert call.duration_ms >= 0


def test_a_model_answer_has_no_fallback_reason() -> None:
    answer = ANSWER | {"source": "model", "model_version": "m-5", "fallback_reason": None}

    call = _ask(_json(answer))

    assert call.answer is not None
    assert (call.answer.source, call.answer.fallback_reason) == ("model", None)


@pytest.mark.parametrize(
    "reason",
    [
        "no_model_configured",
        "timeout",
        "busy",
        "refusal",
        "model_error",
        "invalid_model_output",
    ],
)
def test_every_fallback_reason_of_the_contract_is_read(reason: str) -> None:
    call = _ask(_json(ANSWER | {"fallback_reason": reason}))

    assert call.answer is not None
    assert fallback_of(call.answer.fallback_reason) == (reason, None)


@pytest.mark.parametrize(
    ("given", "recorded"),
    [
        ("rate_limited", ("other", "rate_limited")),
        ("x" * 100, ("other", "x" * 64)),
        ("bad\u202ereason", ("other", None)),
        ("   ", ("other", None)),
        (None, (None, None)),
    ],
    ids=["new-reason", "too-long", "bidi", "blank", "none"],
)
def test_a_fallback_reason_the_contract_does_not_know_is_kept_as_other(
    given: str | None, recorded: tuple[str | None, str | None]
) -> None:
    call = _ask(_json(ANSWER | {"fallback_reason": given}))

    assert call.status == "ok"
    assert call.answer is not None
    assert fallback_of(call.answer.fallback_reason) == recorded


@pytest.mark.parametrize(
    "body",
    [
        b"<html>not json</html>",
        json.dumps({k: v for k, v in ANSWER.items() if k != "source"}).encode(),
        json.dumps(ANSWER | {"source": "oracle"}).encode(),
        json.dumps(ANSWER | {"fallback_reason": 7}).encode(),
        json.dumps(ANSWER | {"contract_version": "2"}).encode(),
        json.dumps(ANSWER | {"model_version": ""}).encode(),
        json.dumps(ANSWER | {"candidates": {"type": "QTY.001"}}).encode(),
        json.dumps(ANSWER | {"candidates": [ANSWER["candidates"][0]] * 5}).encode(),
    ],
    ids=[
        "not-json",
        "no-source",
        "unknown-source",
        "fallback-not-text",
        "other-contract",
        "empty-model-version",
        "candidates-not-a-list",
        "more-than-four",
    ],
)
def test_an_answer_that_breaks_the_contract_is_an_invalid_response(body: bytes) -> None:
    call = _ask(lambda request: httpx.Response(200, content=body))

    assert (call.status, call.answer) == ("invalid_response", None)
    assert call.error == "The response did not match the text-to-finding contract."


def test_a_compressed_or_oversized_answer_is_an_invalid_response() -> None:
    gzip = {"Content-Encoding": "gzip"}
    compressed = _ask(lambda request: httpx.Response(200, content=b"x", headers=gzip))
    huge = _ask(lambda request: httpx.Response(200, content=b" " * 1_000_001))

    assert (compressed.status, compressed.error) == (
        "invalid_response",
        "The response is compressed.",
    )
    assert (huge.status, huge.error) == ("invalid_response", "The response is too large.")


@pytest.mark.parametrize("status", [401, 413, 422, 500, 503])
def test_an_http_error_is_recorded_without_what_the_plugin_said(status: int) -> None:
    call = _ask(_json({"error": {"message": "secret internal detail"}}, status))

    assert (call.status, call.error, call.answer) == ("error", f"http_{status}", None)


def test_a_timeout_a_connection_failure_and_a_crash_are_recorded() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("getaddrinfo failed for internal-host", request=request)

    def crash(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("boom")

    assert (_ask(timeout).status, _ask(timeout).error) == (
        "timeout",
        "The plugin did not answer in time.",
    )
    assert (_ask(unreachable).status, _ask(unreachable).error) == ("error", "ConnectError")
    assert (_ask(crash).status, _ask(crash).error) == ("error", "RuntimeError")


def test_a_redirect_is_not_followed() -> None:
    visited: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        visited.append(request.url.host)
        return httpx.Response(307, headers={"Location": "http://internal.test/v1/findings/suggest"})

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    call = ask_for_suggestions(http, _manifest(), BODY, "service-token")

    assert visited == ["text-to-finding.test"]
    assert (call.status, call.error) == ("error", "http_307")


class _Trickle:
    """A real HTTP server that sends a correct answer a few bytes at a time, so that only a
    deadline on the whole call can cut it short."""

    def __init__(self, pause: float) -> None:
        self._pause = pause
        self._socket = socket.socket()
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(1)
        self.port: int = self._socket.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> _Trickle:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._socket.close()

    def _serve(self) -> None:
        body = json.dumps(ANSWER).encode()
        head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        try:
            connection, _ = self._socket.accept()
            connection.recv(65536)
            for piece in [head, *[body[n : n + 10] for n in range(0, len(body), 10)]]:
                time.sleep(self._pause)
                connection.sendall(piece)
            connection.close()
        except OSError:
            return


def test_timeout_ms_bounds_the_whole_call() -> None:
    with _Trickle(pause=0.08) as server, httpx.Client() as http:
        manifest = _manifest(base_url=f"http://127.0.0.1:{server.port}", timeout_ms=300)
        started = time.monotonic()

        call = ask_for_suggestions(http, manifest, BODY, "service-token")

        elapsed = time.monotonic() - started
    assert (call.status, call.answer) == ("timeout", None)
    assert elapsed < 1.0
