"""``timeout_ms`` is the most a decision waits for a plugin, whatever the plugin does."""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Any

import httpx

from portorium.plugins.client import PluginCall, fetch_signals
from portorium.plugins.contract import PluginManifest
from tests.factories import declaration
from tests.support import manifest_payload


def _manifest(**overrides: Any) -> PluginManifest:
    return PluginManifest.model_validate(manifest_payload(**overrides))


def _answer(*signals: tuple[str, float]) -> dict[str, Any]:
    return {
        "contract_version": "1",
        "model_version": "m-1",
        "signals": [{"name": name, "score": score} for name, score in signals],
    }


class _SlowPlugin:
    """A real HTTP server that answers correctly, a few bytes at a time.

    No single pause is long enough to trip a per-read timeout; only a
    deadline on the whole call can cut it short.
    """

    def __init__(self, pause: float) -> None:
        self._pause = pause
        self._socket = socket.socket()
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(1)
        self.port: int = self._socket.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> _SlowPlugin:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._socket.close()

    def _serve(self) -> None:
        body = json.dumps(_answer(("p_fraud", 0.6))).encode()
        pieces = [
            b"HTTP/1.1 200 OK\r\n",
            *[f"X-Slow-Header-{n}: yes\r\n".encode() for n in range(6)],
            b"Content-Type: application/json\r\n",
            f"Content-Length: {len(body)}\r\n\r\n".encode(),
            *[body[start : start + 20] for start in range(0, len(body), 20)],
        ]
        try:
            connection, _ = self._socket.accept()
            connection.recv(65536)
            for piece in pieces:
                time.sleep(self._pause)
                connection.sendall(piece)
            connection.close()
        except OSError:
            return


def _fetch_from(server: _SlowPlugin, timeout_ms: int) -> tuple[dict[str, float], PluginCall, float]:
    manifest = _manifest(base_url=f"http://127.0.0.1:{server.port}", timeout_ms=timeout_ms)
    started = time.monotonic()
    with httpx.Client() as http:
        signals, (call,) = fetch_signals(
            [manifest], declaration(), "req-1", lambda plugin_id: "token", http
        )
        return signals, call, time.monotonic() - started


def test_plugin_that_answers_within_the_deadline_is_heard() -> None:
    with _SlowPlugin(pause=0.005) as server:
        signals, call, _ = _fetch_from(server, timeout_ms=2000)

    assert (signals, call.status) == ({"ml-scorer.p_fraud": 0.6}, "ok")


def test_core_waits_no_longer_than_the_timeout_even_when_bytes_keep_arriving() -> None:
    with _SlowPlugin(pause=0.1) as server:
        signals, call, elapsed = _fetch_from(server, timeout_ms=300)

    assert (signals, call.status) == ({}, "timeout")
    assert 0.3 <= elapsed < 0.6
    assert 300 <= call.duration_ms < 600


def test_slow_plugin_does_not_hold_back_a_fast_one() -> None:
    def fast(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_answer(("score", 0.9)))

    with _SlowPlugin(pause=0.1) as server:
        slow = _manifest(
            id="slow",
            signals=["p_fraud"],
            base_url=f"http://127.0.0.1:{server.port}",
            timeout_ms=200,
        )
        quick = _manifest(id="quick", signals=["score"], base_url="http://quick.test")
        transport = httpx.MockTransport(fast)
        mounts = {"http://quick.test": transport}
        with httpx.Client(mounts=mounts) as http:
            signals, calls = fetch_signals(
                [slow, quick], declaration(), "req-1", lambda plugin_id: "token", http
            )

    assert signals == {"quick.score": 0.9}
    assert [(call.plugin_id, call.status) for call in calls] == [
        ("slow", "timeout"),
        ("quick", "ok"),
    ]
