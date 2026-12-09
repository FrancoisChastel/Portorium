"""Guards on how policy and rule versions are created and reviewed, checked against stored rows.

Revision ID: 0007
Revises: 0006

0001 keeps a stored policy or rule version from being removed, and freezes its identity, its
author, a policy's document and a published rule's content. Nothing kept a version from being
written without its review: a statement run as the service's role could insert an active policy
or rule version, approve it as its own author, or rewrite its review. This migration gives both
tables what 0003 gave taxonomy and settings versions, following each one's lifecycle, and keeps
0001's triggers as they are.

A policy version goes from draft to active or rejected, and from active to superseded. The review
(``reviewed_by``, ``reviewed_at``, ``review_comment``) is written by the move out of draft, by
someone other than the author for an approval; the author may reject (withdraw) their own draft.

A rule version is submitted (draft to in_review, writing ``submitted_by`` and ``submitted_at``),
then reviewed (in_review to active or rejected, writing the review). Once published it moves
between active and paused, and to superseded or retired. An approval is by someone other than the
author and the submitter; a rejection may be by either, as the service allows.

On PostgreSQL, for each table:

- a BEFORE INSERT trigger accepts only a draft without a review (and, for a rule, without a
  submission). Policy versions reuse 0003's ``portorium_version_created_as_draft``; rule versions
  have their own function, since they also have a submission;
- a BEFORE UPDATE trigger allows only the lifecycle's status moves, and lets the submission and
  the review be written once, by the move that records them. Nothing returns to draft;
- CHECK constraints, which hold even with the triggers switched off: a known status; the
  submission and the review present, with a name that is not empty, exactly when the status says
  they were recorded; and an approved version (active, superseded, and for rules also paused or
  retired) reviewed by someone other than its author (and its submitter). A review time is not
  compared with the creation time: the clocks that wrote existing rows may disagree.

Both tables were released with 0.1, so a database may already hold rows that break the
constraints. They are added ``NOT VALID``, which enforces them on new writes only; then every
stored row is checked. If any breaks one, the upgrade stops with ``UnreviewedVersions``, naming
each table, rule and row (at most ``LISTED_ROWS`` per rule), and since it runs in one transaction
nothing is changed: no stored row is ever rewritten. Otherwise each constraint is validated.
SQLite gets none of this, as in 0003.

Changing either table takes an ACCESS EXCLUSIVE lock held until the upgrade commits, which blocks
decisions; run it with the service stopped, as 0004 requires. Both locks are taken first, with
``LOCK_TIMEOUT``: if another transaction holds them longer, or a deadlock is detected, the upgrade
stops with ``VersionTablesBusy`` instead of waiting. The services take these locks in both orders
(a decision or a policy approval reads policies, then rules; a rule submission or approval locks
its row, then reads the active policy), so no order is free of deadlocks. Policies come first, the
order of decisions, the frequent path; a deadlock with a rule submission or approval then ends
within ``deadlock_timeout`` with one of the two transactions refused.

A role that owns the tables can still remove the triggers and constraints; see SECURITY.md.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from portorium.migrate import UpgradeStopped

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

_POLICY_LIFECYCLE = """
CREATE FUNCTION portorium_policy_version_lifecycle() RETURNS trigger AS $$
DECLARE
    reviewed boolean := OLD.status = 'draft' AND NEW.status IN ('active', 'rejected');
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status
       AND NOT reviewed
       AND NOT (OLD.status = 'active' AND NEW.status = 'superseded') THEN
        RAISE EXCEPTION 'policy_versions: status cannot change from % to %',
            OLD.status, NEW.status;
    END IF;
    IF (NEW.reviewed_by, NEW.reviewed_at, NEW.review_comment)
       IS DISTINCT FROM (OLD.reviewed_by, OLD.reviewed_at, OLD.review_comment)
       AND NOT reviewed THEN
        RAISE EXCEPTION
            'policy_versions: a review is recorded once, when a draft is approved or rejected';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_RULE_LIFECYCLE = """
CREATE FUNCTION portorium_rule_version_lifecycle() RETURNS trigger AS $$
DECLARE
    submitted boolean := OLD.status = 'draft' AND NEW.status = 'in_review';
    reviewed boolean := OLD.status = 'in_review' AND NEW.status IN ('active', 'rejected');
    published boolean := OLD.status IN ('active', 'paused')
        AND NEW.status IN ('active', 'paused', 'superseded', 'retired');
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status
       AND NOT (submitted OR reviewed OR published) THEN
        RAISE EXCEPTION 'rule_versions: status cannot change from % to %',
            OLD.status, NEW.status;
    END IF;
    IF (NEW.submitted_by, NEW.submitted_at) IS DISTINCT FROM (OLD.submitted_by, OLD.submitted_at)
       AND NOT submitted THEN
        RAISE EXCEPTION 'rule_versions: a submission is recorded once, when a draft is submitted';
    END IF;
    IF (NEW.reviewed_by, NEW.reviewed_at, NEW.review_comment)
       IS DISTINCT FROM (OLD.reviewed_by, OLD.reviewed_at, OLD.review_comment)
       AND NOT reviewed THEN
        RAISE EXCEPTION
            'rule_versions: a review is recorded once, when a submitted version is reviewed';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_RULE_CREATED_AS_DRAFT = """
CREATE FUNCTION portorium_rule_version_created_as_draft() RETURNS trigger AS $$
BEGIN
    IF NEW.status IS DISTINCT FROM 'draft'
       OR NEW.submitted_by IS NOT NULL
       OR NEW.submitted_at IS NOT NULL
       OR NEW.reviewed_by IS NOT NULL
       OR NEW.reviewed_at IS NOT NULL
       OR NEW.review_comment IS NOT NULL THEN
        RAISE EXCEPTION
            'rule_versions: a version is created as a draft, without a submission or a review';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

# (name, definition)
_FUNCTIONS = (
    ("portorium_policy_version_lifecycle", _POLICY_LIFECYCLE),
    ("portorium_rule_version_lifecycle", _RULE_LIFECYCLE),
    ("portorium_rule_version_created_as_draft", _RULE_CREATED_AS_DRAFT),
)
_CREATED_AS_DRAFT = "portorium_version_created_as_draft"
"""Created by 0003, for taxonomy and settings versions; policy versions have the same columns."""

# (trigger name, table, event, function). Triggers on the same event fire in name order, so
# 0001's ``*_frozen_*`` triggers still run, and refuse, first.
_TRIGGERS = (
    ("policy_versions_created_as_draft", "policy_versions", "INSERT", _CREATED_AS_DRAFT),
    (
        "policy_versions_lifecycle",
        "policy_versions",
        "UPDATE",
        "portorium_policy_version_lifecycle",
    ),
    (
        "rule_versions_created_as_draft",
        "rule_versions",
        "INSERT",
        "portorium_rule_version_created_as_draft",
    ),
    ("rule_versions_lifecycle", "rule_versions", "UPDATE", "portorium_rule_version_lifecycle"),
)

_POLICY_REVIEW = """
CASE WHEN status = 'draft'
     THEN reviewed_by IS NULL AND reviewed_at IS NULL AND review_comment IS NULL
     ELSE reviewed_by IS NOT NULL AND reviewed_by <> '' AND reviewed_at IS NOT NULL
END
"""
_RULE_SUBMISSION = """
CASE WHEN status = 'draft'
     THEN submitted_by IS NULL AND submitted_at IS NULL
     ELSE submitted_by IS NOT NULL AND submitted_by <> '' AND submitted_at IS NOT NULL
END
"""
_RULE_REVIEW = """
CASE WHEN status IN ('draft', 'in_review')
     THEN reviewed_by IS NULL AND reviewed_at IS NULL AND review_comment IS NULL
     ELSE reviewed_by IS NOT NULL AND reviewed_by <> '' AND reviewed_at IS NOT NULL
END
"""
_RULE_TWO_PEOPLE = """
status NOT IN ('active', 'paused', 'superseded', 'retired')
OR (reviewed_by <> created_by AND reviewed_by <> submitted_by)
"""

# table: ((name, condition, the rule in words), ...). Constraint ``ck_<table>_<name>``.
_CHECKS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "policy_versions": (
        ("status", "status IN ('draft', 'active', 'superseded', 'rejected')", "a known status"),
        (
            "review",
            _POLICY_REVIEW,
            "a named reviewer and a review time out of draft, and no review in draft",
        ),
        (
            "two_people",
            "status NOT IN ('active', 'superseded') OR reviewed_by <> created_by",
            "an active or superseded version approved by someone other than its author",
        ),
    ),
    "rule_versions": (
        (
            "status",
            "status IN ('draft', 'in_review', 'rejected', 'active', 'paused', 'superseded',"
            " 'retired')",
            "a known status",
        ),
        (
            "submission",
            _RULE_SUBMISSION,
            "a named submitter and a submission time out of draft, and none in draft",
        ),
        (
            "review",
            _RULE_REVIEW,
            "a named reviewer and a review time once reviewed, and no review before",
        ),
        (
            "two_people",
            _RULE_TWO_PEOPLE,
            "a published version approved by someone other than its author and its submitter",
        ),
    ),
}

# How a stored row is named in the message, and in what order.
_ROW_NAMES = {
    "policy_versions": ("'version ' || version", "version"),
    "rule_versions": ("rule_id || ' version ' || version", "rule_id, version"),
}
# A row breaks a CHECK constraint when its condition is false; NULL passes, as in PostgreSQL.
_BREAKING = "SELECT {name} FROM {table} WHERE NOT ({condition}) ORDER BY {order}"
LISTED_ROWS = 50
"""The most rows named for each constraint; the others are counted."""

_STOPPED = (
    "Migration 0007 stopped: stored policy or rule versions break the review rules it adds."
    " Nothing was changed. Portorium's services never write such a row; investigate each one"
    " before upgrading (see the upgrade note for migration 0007 in CHANGELOG.md)."
)

LOCK_TIMEOUT = "10s"
# Policies first, as decisions read them; see the docstring.
_LOCK = "LOCK TABLE policy_versions, rule_versions IN ACCESS EXCLUSIVE MODE"
_BUSY_REASONS = {
    "55P03": f"no lock within {LOCK_TIMEOUT}",
    "40P01": "a deadlock with another transaction",
}
"""SQLSTATE: lock_not_available, deadlock_detected."""
_BUSY = (
    "Migration 0007 stopped: policy_versions and rule_versions are in use by other transactions"
    " ({reason}). Nothing was changed. Stop every instance of the service and run the upgrade"
    " again, or retry when nothing else is using these tables."
)


class UnreviewedVersions(UpgradeStopped):
    """Stored policy or rule versions that break the new constraints; the upgrade stops on them."""


class VersionTablesBusy(UpgradeStopped):
    """Policy and rule versions could not be locked in time; the upgrade stops, not waits."""


def _constraint(table: str, name: str) -> str:
    return f"ck_{table}_{name}"


def _lock_tables(bind: sa.Connection) -> None:
    """Lock both tables for the rest of the upgrade, waiting at most ``LOCK_TIMEOUT``."""
    previous = bind.execute(sa.text("SELECT current_setting('lock_timeout')")).scalar_one()
    bind.execute(sa.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    try:
        bind.execute(sa.text(_LOCK))
    except sa.exc.DBAPIError as error:
        reason = _BUSY_REASONS.get(getattr(error.orig, "sqlstate", None) or "")
        if reason is None:
            raise
        raise VersionTablesBusy(_BUSY.format(reason=reason)) from error
    # The locks are held until commit; later statements wait as they would have.
    restore = sa.text("SELECT set_config('lock_timeout', :previous, true)")
    bind.execute(restore, {"previous": previous})


def _create_triggers() -> None:
    for _, definition in _FUNCTIONS:
        op.execute(definition)
    for name, table, event, function in _TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {event} ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        )


def _drop_triggers() -> None:
    for name, table, *_ in _TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON {table}")
    for function, _ in _FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}()")


def _breaking_rows(bind: sa.Connection) -> list[str]:
    """One line per constraint that stored rows break, naming the table, the rule and the rows."""
    lines = []
    for table, checks in _CHECKS.items():
        row_name, order = _ROW_NAMES[table]
        for name, condition, rule in checks:
            query = _BREAKING.format(name=row_name, table=table, condition=condition, order=order)
            rows = bind.execute(sa.text(query)).scalars().all()
            if rows:
                named = ", ".join(rows[:LISTED_ROWS])
                more = len(rows) - LISTED_ROWS
                if more > 0:
                    named += f", and {more} more"
                lines.append(f"- {table}: {rule} ({_constraint(table, name)}): {named}")
    return lines


def _add_checks() -> None:
    """Add the constraints NOT VALID, check every stored row, then validate them."""
    for table, checks in _CHECKS.items():
        for name, condition, _ in checks:
            op.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {_constraint(table, name)} "
                f"CHECK ({condition}) NOT VALID"
            )
    breaking = _breaking_rows(op.get_bind())
    if breaking:
        raise UnreviewedVersions("\n".join([_STOPPED, *breaking]))
    for table, checks in _CHECKS.items():
        for name, _, _ in checks:
            op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT {_constraint(table, name)}")


def _drop_checks() -> None:
    for table, checks in _CHECKS.items():
        for name, _, _ in checks:
            op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {_constraint(table, name)}")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _lock_tables(bind)
        _add_checks()
        _create_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _lock_tables(bind)
        _drop_triggers()
        _drop_checks()
