from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from portorium.audit import service as audit
from portorium.audit.orm import AuditEntry
from tests.support import tampering


def _append(session: Session, n: int) -> AuditEntry:
    return audit.append(session, f"user-{n}", "rule.created", "rule", f"R-{n}", {"n": n})


def test_first_entry_chains_from_sixty_four_zeros_with_the_documented_hash(
    session: Session,
) -> None:
    entry = audit.append(
        session, "alice", "rule.created", "rule", "R-1", {"version": 1, "tags": ("b", "a")}
    )
    session.commit()

    canonical = json.dumps(
        {
            "occurred_at": entry.occurred_at.isoformat(),
            "actor": "alice",
            "action": "rule.created",
            "entity_type": "rule",
            "entity_id": "R-1",
            "details": {"version": 1, "tags": ["b", "a"]},
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    assert entry.seq == 1
    assert entry.prev_hash == "0" * 64
    assert entry.hash == hashlib.sha256((entry.prev_hash + canonical).encode()).hexdigest()


def test_each_entry_links_to_the_previous_hash(session: Session) -> None:
    first, second, third = (_append(session, n) for n in range(3))
    session.commit()

    assert (second.prev_hash, third.prev_hash) == (first.hash, second.hash)
    assert [first.seq, second.seq, third.seq] == [1, 2, 3]
    assert audit.verify(session) == audit.ChainStatus(valid=True, entries=3, first_invalid_seq=None)


def test_empty_log_is_valid(session: Session) -> None:
    assert audit.verify(session) == audit.ChainStatus(valid=True, entries=0, first_invalid_seq=None)


def test_altered_entry_is_reported_as_the_first_invalid_one(session: Session) -> None:
    for n in range(4):
        _append(session, n)
    session.commit()

    with tampering(session):
        session.execute(update(AuditEntry).where(AuditEntry.seq == 2).values(actor="mallory"))

    status = audit.verify(session)
    assert (status.valid, status.first_invalid_seq) == (False, 2)


def test_altered_details_break_the_chain(session: Session) -> None:
    for n in range(2):
        _append(session, n)
    session.commit()

    with tampering(session):
        session.execute(update(AuditEntry).where(AuditEntry.seq == 1).values(details={"n": 99}))

    assert audit.verify(session).first_invalid_seq == 1


def test_removed_entry_in_the_middle_is_detected(session: Session) -> None:
    for n in range(3):
        _append(session, n)
    session.commit()

    with tampering(session):
        session.execute(delete(AuditEntry).where(AuditEntry.seq == 2))

    status = audit.verify(session)
    assert (status.valid, status.entries, status.first_invalid_seq) == (False, 2, 2)


def test_removed_last_entry_is_detected_through_the_head(session: Session) -> None:
    for n in range(3):
        _append(session, n)
    session.commit()

    with tampering(session):
        session.execute(delete(AuditEntry).where(AuditEntry.seq == 3))

    status = audit.verify(session)
    assert (status.valid, status.first_invalid_seq) == (False, 3)


def test_rolled_back_append_leaves_no_entry_and_no_gap(session: Session) -> None:
    _append(session, 0)
    session.commit()

    _append(session, 1)
    session.rollback()
    kept = _append(session, 2)
    session.commit()

    assert kept.seq == 2
    assert audit.verify(session) == audit.ChainStatus(valid=True, entries=2, first_invalid_seq=None)


def test_entries_are_listed_in_order_with_filters_and_a_cursor(session: Session) -> None:
    for n in range(5):
        _append(session, n)
    audit.append(session, "bob", "policy.created", "policy", "1", {})
    session.commit()

    page = audit.list_entries(session, entity_type="rule", after_seq=2, limit=2)
    one = audit.list_entries(session, entity_type="rule", entity_id="R-0")
    everything = audit.list_entries(session)

    assert [entry.seq for entry in page] == [3, 4]
    assert [entry.entity_id for entry in one] == ["R-0"]
    assert [entry.seq for entry in everything] == [1, 2, 3, 4, 5, 6]


def test_entry_that_was_altered_and_rehashed_breaks_the_link_to_the_next_one(
    session: Session,
) -> None:
    for n in range(4):
        _append(session, n)
    session.commit()
    forged = session.get(AuditEntry, 2)
    assert forged is not None

    with tampering(session):
        forged.actor = "mallory"
        forged.hash = audit.recomputed_hash(forged)

    status = audit.verify(session)
    assert forged.hash == audit.recomputed_hash(forged)
    assert (status.valid, status.first_invalid_seq) == (False, 3)


def test_entry_relinked_to_a_forged_predecessor_is_still_caught_at_the_head(
    session: Session,
) -> None:
    for n in range(3):
        _append(session, n)
    session.commit()
    entries = [session.get(AuditEntry, seq) for seq in (1, 2, 3)]
    first, second, third = (entry for entry in entries if entry is not None)

    with tampering(session):
        second.actor = "mallory"
        second.hash = audit.recomputed_hash(second)
        third.prev_hash = second.hash
        third.hash = audit.recomputed_hash(third)

    status = audit.verify(session)
    assert first.hash == second.prev_hash
    assert (status.valid, status.first_invalid_seq) == (False, 4)


DETAILS = {
    "text": "Règle n°7 — «contrôle» ✓",
    "integer": 7,
    "float": 0.1,
    "tiny": 1.5e-07,
    "big": 12345678901234567890,
    "whole_float": 3.0,
    "boolean": True,
    "nothing": None,
    "list": [3, "b", None, [1.25, {"deep": "x"}]],
    "nested": {"z": 1, "a": {"y": [], "b": {}}},
    "empty_string": "",
}


def test_details_survive_storage_unchanged_and_still_hash_the_same(session: Session) -> None:
    written = audit.append(session, "alice", "rule.created", "rule", "R-1", DETAILS)
    recorded_hash = written.hash
    session.commit()
    session.expire_all()

    stored = session.get(AuditEntry, written.seq)

    assert stored is not None
    assert stored.details == DETAILS
    assert audit.canonical_json(stored.details) == audit.canonical_json(DETAILS)
    assert audit.recomputed_hash(stored) == recorded_hash
    assert audit.verify(session) == audit.ChainStatus(valid=True, entries=1, first_invalid_seq=None)
    assert audit.digest(stored.details) == audit.digest(DETAILS)


def test_an_entry_is_linked_when_intact_and_named_by_the_next_entry_or_the_head(
    session: Session,
) -> None:
    first, last = _append(session, 1), _append(session, 2)
    session.commit()

    assert (audit.linked(session, first), audit.linked(session, last)) == (True, True)
    with tampering(session):
        session.execute(update(AuditEntry).where(AuditEntry.seq == 2).values(prev_hash="f" * 64))
    session.expire_all()
    assert (audit.linked(session, first), audit.linked(session, last)) == (False, False)


def test_linked_reads_the_head_before_the_entry_after(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read the other way round, an entry appended between the two reads would make the last
    entry look unlinked: no entry after it, and a head that has moved on."""
    entry = _append(session, 1)
    session.commit()
    reads: list[tuple[str, object]] = []
    original = session.get

    def spy(entity: Any, ident: Any, **options: Any) -> Any:
        reads.append((entity.__name__, ident))
        return original(entity, ident, **options)

    monkeypatch.setattr(session, "get", spy)

    assert audit.linked(session, entry) is True
    assert reads.index(("AuditHead", 1)) < len(reads)
    assert ("AuditEntry", entry.seq + 1) not in reads[: reads.index(("AuditHead", 1))]
