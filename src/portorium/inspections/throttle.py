"""How often an officer may ask the text-to-finding plugin: ``PORTORIUM_SUGGEST_PER_MINUTE``.

Text to finding is the first route that can spend a model's budget on an officer's behalf. Each
officer may ask at most that many times in any 60 seconds; the next request is refused with
``429 too_many_suggestions`` and says how long to wait. The count is kept in the process, so with
several instances behind a load balancer an officer may ask up to that many times per instance.
A refused request does not count.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

WINDOW_SECONDS = 60.0


class PerMinute:
    """At most ``limit`` requests per subject in any ``WINDOW_SECONDS``. Thread-safe."""

    def __init__(self, limit: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit
        self._clock = clock
        self._lock = threading.Lock()
        self._asked: dict[str, deque[float]] = {}

    def take(self, subject: str) -> float | None:
        """Count a request of ``subject`` and return ``None``, or, when it is over the limit,
        the seconds until one more is allowed, without counting it."""
        with self._lock:
            now = self._clock()
            self._forget(now)
            asked = self._asked.setdefault(subject, deque())
            if len(asked) >= self._limit:
                return asked[0] + WINDOW_SECONDS - now
            asked.append(now)
            return None

    def tracked(self) -> int:
        """How many subjects the count holds."""
        with self._lock:
            return len(self._asked)

    def _forget(self, now: float) -> None:
        """Drop requests older than the window, and the subjects left with none."""
        for subject in list(self._asked):
            asked = self._asked[subject]
            while asked and asked[0] <= now - WINDOW_SECONDS:
                asked.popleft()
            if not asked:
                del self._asked[subject]
