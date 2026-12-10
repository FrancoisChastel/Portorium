"""Keep what a standing held, beside the decision and in its index (ADR 0015).

Revision ID: 0008
Revises: 0007

A version of a declaration is held at what its lower versions were given: an amendment never
lowers an outcome. The decision stores its standing, and the outcome before it, in its result.
This revision adds two nullable columns that repeat what the result says, for the queries that
need it without opening the result:

- ``decisions.unheld_control_type``: the control type before the standing held the decision. The
  waiting list asks whether a version's own outcome was a control. Read from the result, the test
  has no statistics, so PostgreSQL misjudges how many decisions pass it and picks slower plans,
  and decompresses each controlled decision's result: at 100,000 declarations the list took three
  times as long and "start next" at one office twenty times
  (``tests/perf/benchmark_waiting_list.py``). On this column, almost always empty, the plans and
  the times are those of the list before. Verification checks it against the result, which the
  audit entry binds.
- ``decision_facts.standing_since_version`` (index version 2): the version the control stands
  since, so statistics and analysts can tell a version held at a lower version's control.

Nothing is backfilled. No decision stored before this revision was held, so both columns are
rightly empty for it, and every fact stored before was derived with index version 1, which records
no standing and keeps verifying with it. On PostgreSQL the append-only triggers of both tables
stay as they are: adding a column changes no row.

Adding a nullable column without a default only changes the catalogue, but it needs an ACCESS
EXCLUSIVE lock on each table, which every decision writes. The locks are taken first, decisions
then facts, the order decisions write them, and waited for at most ``LOCK_TIMEOUT``: if either
table is busy longer, the upgrade stops with ``DecisionTablesBusy`` instead of queueing every
decision behind it. Run it with the service stopped, as 0004 and 0007 require.

Rolling it back drops both columns. Facts written at index version 2 then name a version the
earlier release does not know, and its verification reports them as index mismatches: roll back
only an upgrade that has not decided anything.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from portorium.migrate import UpgradeStopped

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None

LOCK_TIMEOUT = "10s"
_BUSY_REASONS = {
    "55P03": f"no lock within {LOCK_TIMEOUT}",
    "40P01": "a deadlock with another transaction",
}
"""SQLSTATE: lock_not_available, deadlock_detected."""
_BUSY = (
    "Migration 0008 stopped: decisions and decision_facts are in use by other transactions"
    " ({reason}). Nothing was changed. Stop every instance of the service and run the upgrade"
    " again."
)
_LOCK = "LOCK TABLE decisions, decision_facts IN ACCESS EXCLUSIVE MODE"


class DecisionTablesBusy(UpgradeStopped):
    """The decision tables could not be locked in time; the upgrade stops, not waits."""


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
        raise DecisionTablesBusy(_BUSY.format(reason=reason)) from error
    restore = sa.text("SELECT set_config('lock_timeout', :previous, true)")
    bind.execute(restore, {"previous": previous})


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _lock_tables(bind)
    op.add_column("decisions", sa.Column("unheld_control_type", sa.String(32), nullable=True))
    op.add_column(
        "decision_facts", sa.Column("standing_since_version", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _lock_tables(bind)
    op.drop_column("decision_facts", "standing_since_version")
    op.drop_column("decisions", "unheld_control_type")
