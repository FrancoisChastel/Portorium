"""Append-only, hash-chained audit log.

Each entry's hash covers its content and the previous entry's hash, so
altering or removing an entry invalidates everything after it. ``append``
only flushes: the entry commits or rolls back with the change it records.
There is deliberately no update or delete function.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from portorium.audit.orm import AuditEntry, AuditHead
from portorium.canonical import canonical_json as canonical_json
from portorium.canonical import digest as digest
from portorium.db import utcnow

GENESIS_HASH = "0" * 64
_HEAD_ID = 1
_VERIFY_BATCH = 500


@dataclass(frozen=True, slots=True)
class ChainStatus:
    valid: bool
    entries: int
    first_invalid_seq: int | None


def entry_hash(
    prev_hash: str,
    occurred_at: datetime,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: Mapping[str, Any],
) -> str:
    entry = {
        "occurred_at": occurred_at.isoformat(),
        "actor": actor,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "details": details,
    }
    return hashlib.sha256((prev_hash + canonical_json(entry)).encode("utf-8")).hexdigest()


def _locked_head(session: Session) -> AuditHead:
    statement = (
        select(AuditHead)
        .where(AuditHead.id == _HEAD_ID)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    head = session.execute(statement).scalar_one_or_none()
    if head is None:
        head = AuditHead(id=_HEAD_ID, last_seq=0, last_hash=GENESIS_HASH)
        session.add(head)
        session.flush()
    return head


def lock(session: Session) -> None:
    """Take the chain's lock until the caller's transaction ends, before reading what an entry
    it appends will depend on (a decision reads its declaration's lower versions, ADR 0015).

    ``append`` takes the same lock, so every audited write waits for the caller to commit. On
    PostgreSQL it is the head row's lock. SQLite has no row locks and begins a transaction at the
    first write, so the head is written first, unchanged: that takes SQLite's single write lock.
    """
    if session.get_bind().dialect.name == "sqlite":
        session.execute(
            update(AuditHead)
            .where(AuditHead.id == _HEAD_ID)
            .values(last_seq=AuditHead.last_seq)
            .execution_options(synchronize_session=False)
        )
    _locked_head(session)


def append(
    session: Session,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: Mapping[str, Any],
) -> AuditEntry:
    """Add an entry to the caller's transaction and advance the chain head."""
    # Round-tripping through JSON makes what is stored identical to what was hashed.
    stored_details: dict[str, Any] = json.loads(canonical_json(details))
    head = _locked_head(session)
    occurred_at = utcnow()
    entry = AuditEntry(
        seq=head.last_seq + 1,
        occurred_at=occurred_at,
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=stored_details,
        prev_hash=head.last_hash,
        hash=entry_hash(
            head.last_hash, occurred_at, actor, action, entity_type, entity_id, stored_details
        ),
    )
    session.add(entry)
    head.last_seq = entry.seq
    head.last_hash = entry.hash
    session.flush()
    return entry


def recomputed_hash(entry: AuditEntry) -> str:
    return entry_hash(
        entry.prev_hash,
        entry.occurred_at,
        entry.actor,
        entry.action,
        entry.entity_type,
        entry.entity_id,
        entry.details,
    )


def linked(session: Session, entry: AuditEntry) -> bool:
    """Whether ``entry`` is intact and in its place in the chain: its hash matches its content, it
    names the hash of the entry before it, and the entry after it (or the head, for the last one)
    names its hash. Cheaper than ``verify``, which walks the whole chain."""
    if entry.hash != recomputed_hash(entry):
        return False
    previous = session.get(AuditEntry, entry.seq - 1)
    expected_previous = GENESIS_HASH if entry.seq == 1 else (previous and previous.hash)
    if entry.prev_hash != expected_previous:
        return False
    # The head first: an entry appended between the two reads then shows as the next entry,
    # whereas read the other way round it would leave the last entry looking unlinked.
    head = session.get(AuditHead, _HEAD_ID, populate_existing=True)
    if head is None or head.last_seq < entry.seq:
        return False
    if head.last_seq == entry.seq:
        return head.last_hash == entry.hash
    following = session.get(AuditEntry, entry.seq + 1, populate_existing=True)
    return following is not None and following.prev_hash == entry.hash


def verify(session: Session) -> ChainStatus:
    """Walk the chain from the first entry and compare its tip with the head.

    ``first_invalid_seq`` is the first position where an entry is altered or
    missing; a missing tail is reported as the position after the last entry.
    """
    total = session.execute(select(func.count()).select_from(AuditEntry)).scalar_one()
    statement = (
        select(AuditEntry)
        .order_by(AuditEntry.seq)
        .execution_options(yield_per=_VERIFY_BATCH, populate_existing=True)
    )
    last_seq, last_hash = 0, GENESIS_HASH
    for entry in session.execute(statement).scalars():
        expected_seq = last_seq + 1
        if entry.seq != expected_seq:
            return ChainStatus(False, total, min(entry.seq, expected_seq))
        if entry.prev_hash != last_hash or entry.hash != recomputed_hash(entry):
            return ChainStatus(False, total, entry.seq)
        last_seq, last_hash = entry.seq, entry.hash
    head = session.execute(
        select(AuditHead).where(AuditHead.id == _HEAD_ID).execution_options(populate_existing=True)
    ).scalar_one_or_none()
    head_tip = (head.last_seq, head.last_hash) if head else (0, GENESIS_HASH)
    if head_tip != (last_seq, last_hash):
        return ChainStatus(False, total, last_seq + 1)
    return ChainStatus(True, total, None)


def list_entries(
    session: Session,
    entity_type: str | None = None,
    entity_id: str | None = None,
    after_seq: int = 0,
    limit: int = 100,
) -> list[AuditEntry]:
    statement = select(AuditEntry).where(AuditEntry.seq > after_seq)
    if entity_type is not None:
        statement = statement.where(AuditEntry.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(AuditEntry.entity_id == entity_id)
    return list(session.execute(statement.order_by(AuditEntry.seq).limit(limit)).scalars())
