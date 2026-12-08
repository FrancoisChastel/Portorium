"""Active time: how long an inspection was open, from the server's own timestamps.

Opening, pausing, resuming, entering and leaving ``pending_external`` and signing are events the
server times. An inspection is active while it is open: from opening, resuming or leaving
``pending_external``, until it is paused, sent to ``pending_external`` or signed. Officers may
add a note about time; they never type a time.

Pure: values in, values out. The caller says until when an open inspection counts.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from portorium.inspections.state import ClockEntry

_STARTS = frozenset({"opened", "resumed", "pending_left"})
_STOPS = frozenset({"paused", "pending_entered", "signed"})


def active_time(clock: Sequence[ClockEntry], until: datetime) -> timedelta:
    """The total time the inspection was open, counting an open period up to ``until``."""
    total = timedelta()
    since: datetime | None = None
    for entry in clock:
        if entry.kind in _STARTS and since is None:
            since = entry.at
        elif entry.kind in _STOPS and since is not None:
            total += max(entry.at - since, timedelta())
            since = None
    if since is not None:
        total += max(until - since, timedelta())
    return total
