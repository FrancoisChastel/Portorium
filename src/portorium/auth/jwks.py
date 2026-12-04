"""Find the identity provider's signing key for a token.

A token names its key with ``kid``. When no cached key matches, the key set
is fetched again in case the provider rotated its keys, but at most once a
minute: the ``kid`` is attacker-controlled, and without a limit anyone could
make the core call the provider on every request.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Protocol

import jwt

MIN_REFRESH_INTERVAL_SECONDS = 60


class JwkSetSource(Protocol):
    """What ``jwt.PyJWKClient`` offers: the cached key set, or a fresh one on ``refresh``."""

    def get_signing_keys(self, refresh: bool = False) -> list[jwt.PyJWK]: ...


class ThrottledJwks:
    def __init__(self, source: JwkSetSource, clock: Callable[[], float] = time.monotonic) -> None:
        self._source = source
        self._clock = clock
        self._lock = threading.Lock()
        self._last_forced_refresh: float | None = None

    def get_signing_key_from_jwt(self, token: str | bytes) -> jwt.PyJWK:
        key_id = jwt.get_unverified_header(token).get("kid")
        key = self._find(key_id, refresh=False)
        if key is None and self._may_refresh():
            key = self._find(key_id, refresh=True)
        if key is None:
            raise jwt.PyJWKClientError("No signing key matches this token.")
        return key

    def _find(self, key_id: object, *, refresh: bool) -> jwt.PyJWK | None:
        for key in self._source.get_signing_keys(refresh=refresh):
            if key.key_id == key_id:
                return key
        return None

    def _may_refresh(self) -> bool:
        with self._lock:
            now = self._clock()
            last = self._last_forced_refresh
            if last is not None and now - last < MIN_REFRESH_INTERVAL_SECONDS:
                return False
            self._last_forced_refresh = now
            return True
