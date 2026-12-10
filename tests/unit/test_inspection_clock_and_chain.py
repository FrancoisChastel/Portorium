"""Active time comes from server-timed events; the chain shows any change to them."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from portorium.inspections.chain import GENESIS_HASH, chain_status, verify_chain
from portorium.inspections.clock import active_time
from portorium.inspections.events import (
    Paused,
    PendingEntered,
    PendingLeft,
    Resumed,
    TimeNoteAdded,
    stored_payload,
)
from portorium.inspections.state import ClockEntry
from tests.inspection_drafts import T0, Draft


def _clock(*entries: tuple[str, int]) -> list[ClockEntry]:
    return [
        ClockEntry.model_validate({"kind": kind, "at": T0 + timedelta(minutes=minutes)})
        for kind, minutes in entries
    ]


CLOCKS = [
    ("open-until-now", [("opened", 0)], 30, 30),
    ("paused", [("opened", 0), ("paused", 10)], 30, 10),
    ("paused-resumed", [("opened", 0), ("paused", 10), ("resumed", 25)], 30, 15),
    (
        "pending-and-back",
        [("opened", 0), ("pending_entered", 5), ("pending_left", 65), ("paused", 70)],
        90,
        10,
    ),
    ("signed", [("opened", 0), ("paused", 5), ("resumed", 10), ("signed", 12)], 99, 7),
    ("until-before-start", [("opened", 0)], -5, 0),
]


@pytest.mark.parametrize(
    ("entries", "until", "minutes"),
    [case[1:] for case in CLOCKS],
    ids=[case[0] for case in CLOCKS],
)
def test_active_time_counts_only_while_open(
    entries: list[tuple[str, int]], until: int, minutes: int
) -> None:
    clock = _clock(*entries)

    assert active_time(clock, T0 + timedelta(minutes=until)) == timedelta(minutes=minutes)


def test_the_clock_is_kept_from_the_events() -> None:
    draft = Draft.opened().add(Paused(), minutes=4).add(Resumed(), minutes=9)
    draft.add(
        PendingEntered(reason="other", note="Seal register", expected_on=date(2026, 7, 1)),
        minutes=10,
    )
    draft.add(PendingLeft(), minutes=40)

    clock = draft.state.clock

    assert [entry.kind for entry in clock] == [
        "opened",
        "paused",
        "resumed",
        "pending_entered",
        "pending_left",
    ]
    assert active_time(clock, T0 + timedelta(minutes=45)) == timedelta(minutes=10)


@dataclass(frozen=True)
class Stored:
    """An event as the database holds it."""

    inspection_id: str
    sequence: int
    kind: str
    payload: dict[str, Any]
    actor: str
    at: datetime
    previous_hash: str
    hash: str


def _stored() -> list[Stored]:
    draft = Draft.opened().add(TimeNoteAdded(note="one")).add(Paused()).add(Resumed())
    return [
        Stored(
            event.inspection_id,
            event.sequence,
            event.kind,
            stored_payload(event.payload),
            event.actor,
            event.at,
            event.previous_hash,
            event.hash,
        )
        for event in draft.events
    ]


def test_an_untouched_chain_verifies() -> None:
    status = verify_chain("I-1", _stored())

    assert (status.valid, status.events, status.first_invalid_sequence) == (True, 4, None)
    assert _stored()[0].previous_hash == GENESIS_HASH


TAMPERING = [
    ("payload", lambda e: [e[0], replace(e[1], payload={"note": "two"}), *e[2:]], 2),
    ("actor", lambda e: [e[0], e[1], replace(e[2], actor="mallory"), e[3]], 3),
    ("time", lambda e: [*e[:3], replace(e[3], at=e[3].at + timedelta(seconds=1))], 4),
    ("kind", lambda e: [e[0], e[1], replace(e[2], kind="resumed"), e[3]], 3),
    ("removed", lambda e: [e[0], *e[2:]], 2),
    ("reordered", lambda e: [e[0], e[2], e[1], e[3]], 2),
    ("truncated-start", lambda e: e[1:], 1),
    ("other-inspection", lambda e: [replace(e[0], inspection_id="I-2"), *e[1:]], 1),
    (
        "rehashed-alone",
        lambda e: [e[0], replace(e[1], payload={"note": "two"}, hash="f" * 64), *e[2:]],
        2,
    ),
]


@pytest.mark.parametrize(
    ("tamper", "first_invalid"),
    [case[1:] for case in TAMPERING],
    ids=[case[0] for case in TAMPERING],
)
def test_tampering_with_the_chain_is_detected(tamper: Any, first_invalid: int) -> None:
    status = verify_chain("I-1", tamper(_stored()))

    assert (status.valid, status.first_invalid_sequence) == (False, first_invalid)


HEADS = [
    ("agrees", lambda e: e, 4, None),
    ("dangling-event", lambda e: e, 3, 4),
    ("tail-removed", lambda e: e[:2], 4, 3),
    ("head-names-another-hash", lambda e: e, 4, 4),
]


@pytest.mark.parametrize(
    ("events", "head", "first_invalid"),
    [case[1:] for case in HEADS],
    ids=[case[0] for case in HEADS],
)
def test_the_chain_must_end_at_the_head_of_its_inspection(
    events: Any, head: int, first_invalid: int | None
) -> None:
    stored = events(_stored())
    head_hash = _stored()[head - 1].hash
    if first_invalid == head == 4:
        head_hash = "f" * 64

    status = chain_status("I-1", stored, head, head_hash)

    assert (status.valid, status.first_invalid_sequence) == (first_invalid is None, first_invalid)
