"""Find declarations by the start of their identifier, and where they now are.

Revision ID: 0009
Revises: 0008

The console finds a declaration from the first characters of its identifier, whatever their case
(``GET /v1/declarations?q=``). The query is ``lower(declaration_id) LIKE 'prefix%'``. On
PostgreSQL the unique index on ``(declaration_id, declaration_version)`` cannot serve it unless
the database's collation is ``C``, so this revision adds an expression index on
``lower(declaration_id)`` with ``text_pattern_ops``, which serves a prefix under any collation.
SQLite has no such need at the scale it is used for, and gets nothing.

A declaration is at the office of its latest version. The waiting list of an office reads the
versions declarations wait since, through the index on the office of controlled decisions
(migration 0005); a declaration amended to another office is found at it from its latest version,
which a standing holds (ADR 0015). A second, partial index on the office of held versions,
``ix_decisions_held_office``, serves that: held versions are few, so it is small.

Building the index takes a SHARE lock on ``decisions``, which every decision writes: decisions wait
until it is built, which takes about as long as reading the table once. The lock is waited for at
most ``LOCK_TIMEOUT``; if the table is busy longer, the upgrade stops with ``DecisionsBusy``
instead of queueing every decision behind it. Run it with the service stopped, as 0004, 0007 and
0008 require.

Rolling it back drops both indexes; searches then read the whole table, and the waiting list of
an office reads every held version.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from portorium.migrate import UpgradeStopped

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None

LOCK_TIMEOUT = "10s"
_BUSY_REASONS = {
    "55P03": f"no lock within {LOCK_TIMEOUT}",
    "40P01": "a deadlock with another transaction",
}
"""SQLSTATE: lock_not_available, deadlock_detected."""
_BUSY = (
    "Migration 0009 stopped: decisions is in use by other transactions ({reason}). Nothing was"
    " changed. Stop every instance of the service and run the upgrade again."
)
_INDEX = "ix_decisions_declaration_id_prefix"
_HELD_INDEX = "ix_decisions_held_office"


class DecisionsBusy(UpgradeStopped):
    """The decisions table could not be locked in time; the upgrade stops, not waits."""


def _lock_decisions(bind: sa.Connection) -> None:
    """Lock the table for the rest of the upgrade, waiting at most ``LOCK_TIMEOUT``."""
    previous = bind.execute(sa.text("SELECT current_setting('lock_timeout')")).scalar_one()
    bind.execute(sa.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    try:
        bind.execute(sa.text("LOCK TABLE decisions IN SHARE MODE"))
    except sa.exc.DBAPIError as error:
        reason = _BUSY_REASONS.get(getattr(error.orig, "sqlstate", None) or "")
        if reason is None:
            raise
        raise DecisionsBusy(_BUSY.format(reason=reason)) from error
    restore = sa.text("SELECT set_config('lock_timeout', :previous, true)")
    bind.execute(restore, {"previous": previous})


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    _lock_decisions(bind)
    op.execute(f"CREATE INDEX {_INDEX} ON decisions (lower(declaration_id) text_pattern_ops)")
    op.execute(
        f"CREATE INDEX {_HELD_INDEX} ON decisions ((declaration ->> 'office')) "
        "WHERE unheld_control_type IS NOT NULL"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP INDEX {_HELD_INDEX}")
        op.execute(f"DROP INDEX {_INDEX}")
