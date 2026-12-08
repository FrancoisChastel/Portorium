"""The hash chain of an inspection's events.

Each event's hash covers its inspection, its place in the chain, its kind, its payload, who
wrote it and when, and the hash of the event before it, so changing, removing or reordering an
event breaks every hash after it. The chain belongs to one inspection: drafts never touch the
global audit log, whose lock serialises every audited write.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from portorium.canonical import digest

GENESIS_HASH = "0" * 64
"""The ``previous_hash`` of the first event, and the head of an inspection with none."""


class Link(Protocol):
    """A stored event, as far as the chain is concerned."""

    @property
    def inspection_id(self) -> str: ...
    @property
    def sequence(self) -> int: ...
    @property
    def kind(self) -> str: ...
    @property
    def payload(self) -> dict[str, Any]: ...
    @property
    def actor(self) -> str: ...
    @property
    def at(self) -> datetime: ...
    @property
    def previous_hash(self) -> str: ...
    @property
    def hash(self) -> str: ...


def event_hash(
    inspection_id: str,
    sequence: int,
    kind: str,
    payload: Mapping[str, Any],
    actor: str,
    at: datetime,
    previous_hash: str,
) -> str:
    return digest(
        {
            "inspection_id": inspection_id,
            "sequence": sequence,
            "kind": kind,
            "payload": payload,
            "actor": actor,
            "at": at.isoformat(),
            "previous_hash": previous_hash,
        }
    )


def recomputed(link: Link) -> str:
    return event_hash(
        link.inspection_id,
        link.sequence,
        link.kind,
        link.payload,
        link.actor,
        link.at,
        link.previous_hash,
    )


@dataclass(frozen=True, slots=True)
class ChainStatus:
    valid: bool
    events: int
    first_invalid_sequence: int | None
    """The first position where an event is altered, missing or out of place."""


def verify_chain(inspection_id: str, links: Sequence[Link]) -> ChainStatus:
    """Walk the events in order: they must belong to the inspection, be numbered from 1 without
    a gap, each name the hash of the one before, and each hash must match its content."""
    previous = GENESIS_HASH
    for expected, link in enumerate(links, start=1):
        if link.sequence != expected:
            return ChainStatus(False, len(links), min(link.sequence, expected))
        intact = link.hash == recomputed(link)
        if link.inspection_id != inspection_id or link.previous_hash != previous or not intact:
            return ChainStatus(False, len(links), expected)
        previous = link.hash
    return ChainStatus(True, len(links), None)


def chain_status(
    inspection_id: str, links: Sequence[Link], head_sequence: int, head_hash: str
) -> ChainStatus:
    """``verify_chain``, and the chain must end exactly at the inspection's head: an event stored
    past the head, or a head past the last event stored, is reported where it starts."""
    status = verify_chain(inspection_id, links)
    if not status.valid:
        return status
    if len(links) != head_sequence:
        return ChainStatus(False, len(links), min(len(links), head_sequence) + 1)
    if links and links[-1].hash != head_hash:
        return ChainStatus(False, len(links), len(links))
    return status
