"""Record a decision's standing in the decision index (index version 2, ADR 0015).

Revision ID: 0008
Revises: 0007

A version of a declaration is held at what its lower versions were given: an amendment never
lowers an outcome. The decision stores its standing in its result; index version 2 repeats, on the
decision's fact, the version the control stands since (``standing_since_version``), so statistics
and analysts can tell a version held at a lower version's control without opening the result.

The column is nullable and nothing is backfilled. Every fact stored before this revision was
derived with index version 1, which records no standing, and keeps verifying with it; no decision
with a standing exists before the release that brings this revision. On PostgreSQL the table's
append-only triggers stay as they are: adding a column changes no row.

Adding a nullable column without a default only changes the catalogue, but it needs an ACCESS
EXCLUSIVE lock on ``decision_facts``, which every decision writes. The lock is waited for at most
``LOCK_TIMEOUT``: if the table is busy longer, the upgrade stops with ``DecisionFactsBusy`` instead
of queueing every decision behind it. Run it with the service stopped, as 0004 and 0007 require.

Rolling back drops the column. Facts written at index version 2 then name a version the earlier
release does not know, and its verification reports them as index mismatches: roll back only an
upgrade that has not decided anything.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from portorium.migrate import UpgradeStopped

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

TABLE = "decision_facts"
COLUMN = "standing_since_version"
LOCK_TIMEOUT = "10s"
_BUSY_REASONS = {
    "55P03": f"no lock within {LOCK_TIMEOUT}",
    "40P01": "a deadlock with another transaction",
}
"""SQLSTATE: lock_not_available, deadlock_detected."""
_BUSY = (
    "Migration 0008 stopped: decision_facts is in use by other transactions ({reason}). Nothing "
    "was changed. Stop every instance of the service and run the upgrade again."
)


class DecisionFactsBusy(UpgradeStopped):
    """The decision facts could not be locked in time; the upgrade stops, not waits."""


def _lock_table(bind: sa.Connection) -> None:
    """Lock the table for the rest of the upgrade, waiting at most ``LOCK_TIMEOUT``."""
    previous = bind.execute(sa.text("SELECT current_setting('lock_timeout')")).scalar_one()
    bind.execute(sa.text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    try:
        bind.execute(sa.text(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE"))
    except sa.exc.DBAPIError as error:
        reason = _BUSY_REASONS.get(getattr(error.orig, "sqlstate", None) or "")
        if reason is None:
            raise
        raise DecisionFactsBusy(_BUSY.format(reason=reason)) from error
    restore = sa.text("SELECT set_config('lock_timeout', :previous, true)")
    bind.execute(restore, {"previous": previous})


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _lock_table(bind)
    op.add_column(TABLE, sa.Column(COLUMN, sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _lock_table(bind)
    op.drop_column(TABLE, COLUMN)
