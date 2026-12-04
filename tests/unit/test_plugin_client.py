from __future__ import annotations

import gzip
import json
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from portorium.plugins.client import MAX_RESPONSE_BYTES, PluginCall, fetch_signals
from portorium.plugins.contract import PluginManifest
from tests.factories import declaration
from tests.support import manifest_payload

Handler = Callable[[httpx.Request], httpx.Response]


def _manifest(**overrides: Any) -> PluginManifest:
    return PluginManifest.model_validate(manifest_payload(**overrides))


def _answer(*signals: tuple[str, float], model_version: str = "m-1") -> dict[str, Any]:
    return {
        "contract_version": "1",
        "model_version": model_version,
        "signals": [{"name": name, "score": score} for name, score in signals],
    }


def _json(body: Any, status: int = 200) -> Handler:
    return lambda request: httpx.Response(status, json=body)


def _fetch(
    handler: Handler, *manifests: PluginManifest
) -> tuple[dict[str, float], list[PluginCall]]:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return fetch_signals(
        manifests or [_manifest()],
        declaration(),
        "req-1",
        lambda plugin_id: f"token-for-{plugin_id}",
        http,
    )


def test_scores_are_merged_under_the_plugin_id_and_the_call_is_recorded() -> None:
    signals, calls = _fetch(_json(_answer(("p_fraud", 0.82), model_version="xgb-7")))

    assert signals == {"ml-scorer.p_fraud": 0.82}
    (call,) = calls
    assert call.model_dump(exclude={"duration_ms"}) == {
        "plugin_id": "ml-scorer",
        "plugin_version": "1.2.0",
        "status": "ok",
        "model_version": "xgb-7",
        "error": None,
        "dropped_signals": [],
    }
    assert call.duration_ms >= 0


def test_request_follows_the_contract() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_answer(("p_fraud", 0.1)))

    _fetch(handler, _manifest(base_url="http://ml-scorer.test/prefix/"))

    (request,) = seen
    body = json.loads(request.content)
    assert (request.method, str(request.url)) == ("POST", "http://ml-scorer.test/prefix/v1/signals")
    assert request.headers["Authorization"] == "Bearer token-for-ml-scorer"
    assert request.headers["Content-Type"] == "application/json"
    assert (body["contract_version"], body["request_id"]) == ("1", "req-1")
    assert body["declaration"]["declaration_id"] == "D-2026-000001"
    assert body["declaration"]["line_items"][0]["customs_value"] == "10000"


def test_providers_are_called_in_parallel() -> None:
    together = threading.Barrier(2)

    def handler(request: httpx.Request) -> httpx.Response:
        together.wait(timeout=5)
        return httpx.Response(200, json=_answer(("score", 0.5)))

    first = _manifest(id="one", signals=["score"], base_url="http://one.test")
    second = _manifest(id="two", signals=["score"], base_url="http://two.test")

    signals, calls = _fetch(handler, first, second)

    assert signals == {"one.score": 0.5, "two.score": 0.5}
    assert [(call.plugin_id, call.status) for call in calls] == [("one", "ok"), ("two", "ok")]


def test_each_plugin_gets_a_token_for_itself_only() -> None:
    tokens: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        tokens[request.url.host] = request.headers["Authorization"]
        return httpx.Response(200, json=_answer(("score", 0.5)))

    first = _manifest(id="one", signals=["score"], base_url="http://one.test")
    second = _manifest(id="two", signals=["score"], base_url="http://two.test")

    _fetch(handler, first, second)

    assert tokens == {"one.test": "Bearer token-for-one", "two.test": "Bearer token-for-two"}


def test_timeout_is_recorded_and_other_plugins_still_contribute() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "slow.test":
            raise httpx.ReadTimeout("too slow", request=request)
        return httpx.Response(200, json=_answer(("score", 0.9)))

    slow = _manifest(id="slow", signals=["score"], base_url="http://slow.test")
    fast = _manifest(id="fast", signals=["score"], base_url="http://fast.test")

    signals, calls = _fetch(handler, slow, fast)

    assert signals == {"fast.score": 0.9}
    assert [(call.plugin_id, call.status) for call in calls] == [
        ("slow", "timeout"),
        ("fast", "ok"),
    ]
    assert calls[0].model_version is None


def test_the_manifest_timeout_is_applied_to_the_request() -> None:
    timeouts: list[dict[str, float]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"])
        return httpx.Response(200, json=_answer(("p_fraud", 0.1)))

    _fetch(handler, _manifest(timeout_ms=1500))

    assert set(timeouts[0].values()) == {1.5}


@pytest.mark.parametrize("status", [500, 503, 404, 401, 204])
def test_unexpected_http_status_is_an_error(status: int) -> None:
    signals, (call,) = _fetch(_json({"detail": "secret internal detail"}, status))

    assert signals == {}
    assert (call.status, call.error) == ("error", f"http_{status}")


def test_connection_failure_is_an_error_without_exception_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("getaddrinfo failed for internal-host", request=request)

    signals, (call,) = _fetch(handler)

    assert signals == {}
    assert (call.status, call.error) == ("error", "ConnectError")


def test_unexpected_failure_never_escapes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("boom")

    signals, (call,) = _fetch(handler)

    assert signals == {}
    assert (call.status, call.error) == ("error", "RuntimeError")


def test_redirects_are_not_followed() -> None:
    visited: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        visited.append(request.url.host)
        return httpx.Response(302, headers={"Location": "http://internal.test/v1/signals"})

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    signals, (call,) = fetch_signals(
        [_manifest()], declaration(), "req-1", lambda plugin_id: "token", http
    )

    assert visited == ["ml-scorer.test"]
    assert (signals, call.status, call.error) == ({}, "error", "http_302")


@pytest.mark.parametrize(
    "body",
    [
        b"<html>not json</html>",
        json.dumps({"signals": [{"name": "p_fraud", "score": 0.5}]}).encode(),
        json.dumps(_answer(("p_fraud", 1.5))).encode(),
        json.dumps(_answer(("p_fraud", -0.1))).encode(),
        json.dumps(_answer(("P-FRAUD", 0.5))).encode(),
        json.dumps(_answer(("p_fraud", 0.2), ("p_fraud", 0.9))).encode(),
        json.dumps({**_answer(("p_fraud", 0.5)), "contract_version": "2"}).encode(),
        b"[]",
    ],
    ids=[
        "not-json",
        "no-model-version",
        "score-above-one",
        "negative-score",
        "bad-signal-name",
        "duplicate-signal",
        "other-contract-version",
        "wrong-shape",
    ],
)
def test_body_that_breaks_the_contract_is_an_invalid_response(body: bytes) -> None:
    signals, (call,) = _fetch(lambda request: httpx.Response(200, content=body))

    assert signals == {}
    assert call.status == "invalid_response"
    assert call.error is not None
    assert call.model_version is None


def _padded_answer(size: int) -> bytes:
    """A contract-conforming answer of exactly ``size`` bytes; unknown fields are ignored."""
    base = json.dumps({**_answer(("p_fraud", 0.4)), "padding": ""}).encode()
    return json.dumps({**_answer(("p_fraud", 0.4)), "padding": "x" * (size - len(base))}).encode()


def test_valid_answer_is_accepted_up_to_the_size_cap_and_refused_one_byte_over() -> None:
    at_cap, over_cap = _padded_answer(MAX_RESPONSE_BYTES), _padded_answer(MAX_RESPONSE_BYTES + 1)

    accepted, (ok,) = _fetch(lambda request: httpx.Response(200, content=at_cap))
    refused, (too_large,) = _fetch(lambda request: httpx.Response(200, content=over_cap))

    assert (len(at_cap), len(over_cap)) == (MAX_RESPONSE_BYTES, MAX_RESPONSE_BYTES + 1)
    assert (accepted, ok.status) == ({"ml-scorer.p_fraud": 0.4}, "ok")
    assert (refused, too_large.status) == ({}, "invalid_response")
    assert too_large.error == "The response is too large."


def test_core_asks_for_an_uncompressed_answer() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_answer(("p_fraud", 0.1)))

    _fetch(handler)

    assert seen[0].headers["Accept-Encoding"] == "identity"


class _RecordingBody(httpx.SyncByteStream):
    """A response body that remembers whether anyone started reading it."""

    def __init__(self, content: bytes) -> None:
        self._content = content
        self.was_read = False

    def __iter__(self) -> Iterator[bytes]:
        self.was_read = True
        yield self._content


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "br", "identity", "gzip, gzip"])
def test_compressed_answer_is_refused_without_being_read(encoding: str) -> None:
    bomb = _RecordingBody(gzip.compress(b"0" * 5_000_000))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=bomb, headers={"Content-Encoding": encoding})

    signals, (call,) = _fetch(handler)

    assert (signals, call.status) == ({}, "invalid_response")
    assert call.error == "The response is compressed."
    assert bomb.was_read is False


def test_body_that_keeps_trickling_past_the_deadline_is_a_timeout() -> None:
    def trickle() -> Iterator[bytes]:
        yield b"{"
        time.sleep(0.15)
        yield b"}"

    slow = _manifest(timeout_ms=100)

    signals, (call,) = _fetch(lambda request: httpx.Response(200, content=trickle()), slow)

    assert (signals, call.status) == ({}, "timeout")


def test_undeclared_signals_are_dropped_and_noted() -> None:
    answer = _answer(("p_fraud", 0.3), ("surprise", 0.99), ("another", 0.5))

    signals, (call,) = _fetch(_json(answer))

    assert signals == {"ml-scorer.p_fraud": 0.3}
    assert (call.status, call.dropped_signals) == ("ok", ["another", "surprise"])


def test_unknown_fields_in_the_answer_are_ignored() -> None:
    answer = {**_answer(("p_fraud", 0.3)), "debug": {"x": 1}}

    signals, (call,) = _fetch(_json(answer))

    assert (signals, call.status) == ({"ml-scorer.p_fraud": 0.3}, "ok")


def test_only_signal_providers_are_called() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("an assistant must not be asked for signals")

    assistant = _manifest(id="legal", kind="assistant", signals=[])

    assert _fetch(handler, assistant) == ({}, [])
