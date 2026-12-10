"""Storing policy, taxonomy, settings and rule versions the only way the database accepts them.

On PostgreSQL a version is inserted as a draft and then moves along its lifecycle, reviewed by
someone other than its author (migrations 0003 and 0007). Tests that need versions in other
statuses go through these helpers instead of writing those statuses directly.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy.orm import Session

from tests.support import rule_row

_REVIEWED_FIRST = {"superseded": 0, "rejected": 1, "active": 2, "draft": 3}
"""The order in which ``add_versions`` reviews its versions, so that no two are active at once."""


def add_versions(session: Session, row: Callable[[str], Any], statuses: Sequence[str]) -> list[Any]:
    """Store policy, taxonomy or settings versions with ``statuses``, numbered in that order.

    Each is created as a draft and then reviewed by someone else, the only way
    the database accepts them: a superseded version is approved, then
    superseded. ``row`` is ``policy_row``, ``taxonomy_row`` or ``settings_row``.
    """
    versions = [row("draft") for _ in statuses]
    session.add_all(versions)
    session.flush()
    review_versions(session, versions, statuses)
    return versions


def review_versions(session: Session, versions: Sequence[Any], statuses: Sequence[str]) -> None:
    """Move stored drafts of policy, taxonomy or settings versions to ``statuses``, reviewed by
    someone other than their author, as ``add_versions`` does."""
    from portorium.db import utcnow

    for version, status in sorted(zip(versions, statuses, strict=True), key=_review_order):
        if status == "draft":
            continue
        version.status = "rejected" if status == "rejected" else "active"
        version.reviewed_by, version.reviewed_at, version.review_comment = (
            "reviewer",
            utcnow(),
            "reviewed",
        )
        session.flush()
        if status == "superseded":
            version.status = "superseded"
            session.flush()


def _review_order(pair: tuple[Any, str]) -> int:
    return _REVIEWED_FIRST[pair[1]]


_RULE_STEPS: dict[str, tuple[str, ...]] = {
    "draft": (),
    "in_review": ("in_review",),
    "rejected": ("in_review", "rejected"),
    "active": ("in_review", "active"),
    "paused": ("in_review", "active", "paused"),
    "superseded": ("in_review", "active", "superseded"),
    "retired": ("in_review", "active", "retired"),
}
"""The moves that bring a new rule version to each status, as the rule lifecycle makes them."""
_RULE_STORED_FIRST = {
    "rejected": 0,
    "superseded": 0,
    "retired": 0,
    "active": 1,
    "paused": 1,
    "in_review": 2,
    "draft": 2,
}
"""The order in which ``add_rule_versions`` stores its versions, so that a rule never has two
versions open or two published at once."""


def add_rule_version(session: Session, version: int, status: str, **overrides: Any) -> Any:
    """Store a rule version with ``status`` the only way the database accepts it: inserted as a
    draft (``rule_row``), submitted by its author, then reviewed by ``reviewer``."""
    from portorium.db import utcnow

    rule = rule_row(version, "draft", **overrides)
    session.add(rule)
    session.flush()
    for step in _RULE_STEPS[status]:
        rule.status = step
        if step == "in_review":
            rule.submitted_by, rule.submitted_at = rule.created_by, utcnow()
        elif step in {"active", "rejected"} and rule.reviewed_by is None:
            rule.reviewed_by, rule.reviewed_at, rule.review_comment = (
                "reviewer",
                utcnow(),
                "reviewed",
            )
        session.flush()
    return rule


def add_rule_versions(session: Session, statuses: Sequence[str]) -> list[Any]:
    """Store versions 1, 2, ... of one rule with ``statuses``, as ``add_rule_version`` does."""
    numbered = sorted(enumerate(statuses, start=1), key=lambda pair: _RULE_STORED_FIRST[pair[1]])
    stored = {version: add_rule_version(session, version, status) for version, status in numbered}
    return [stored[version] for version in sorted(stored)]
