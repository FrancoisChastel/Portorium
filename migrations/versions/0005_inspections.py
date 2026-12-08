"""Inspections and their hash-chained events.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_SUBJECT = sa.String(256)
_HASH = sa.String(64)
_UNSIGNED = sa.text("status <> 'signed'")
_CONTROLLED = sa.text("control_type <> 'none'")
_REFUSE = "portorium_refuse_change"
"""Created by 0001."""

# PostgreSQL triggers, in the style of 0001 to 0004: the database refuses what the application
# never does. An inspection is created open, with no event yet. What it was opened on never
# changes. Every change to it appends an event: its head (last_sequence, last_hash) only moves
# forward, and only to the last event stored. A signed inspection (signing comes with the
# report) never changes and takes no event. Events are never changed or removed, and each one
# follows the last, naming its hash. A role that owns the tables can still remove the triggers;
# see SECURITY.md.

_CREATED_OPEN = """
CREATE FUNCTION portorium_inspection_created_open() RETURNS trigger AS $$
BEGIN
    IF NEW.status IS DISTINCT FROM 'open'
       OR NEW.last_sequence IS DISTINCT FROM 0
       OR NEW.last_hash IS DISTINCT FROM repeat('0', 64)
       OR NEW.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'inspections: an inspection is created open, with no event yet';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_PROTECT_INSPECTION = """
CREATE FUNCTION portorium_protect_inspection() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'signed' THEN
        RAISE EXCEPTION 'inspections: a signed inspection cannot change';
    END IF;
    IF (NEW.id, NEW.decision_id, NEW.controlling_decision_id, NEW.declaration_id,
        NEW.declaration_version, NEW.office, NEW.opened_at, NEW.taxonomy_version,
        NEW.settings_version, NEW.policy_version)
       IS DISTINCT FROM
       (OLD.id, OLD.decision_id, OLD.controlling_decision_id, OLD.declaration_id,
        OLD.declaration_version, OLD.office, OLD.opened_at, OLD.taxonomy_version,
        OLD.settings_version, OLD.policy_version) THEN
        RAISE EXCEPTION 'inspections: what an inspection was opened on cannot change';
    END IF;
    IF NEW.last_sequence <= OLD.last_sequence THEN
        RAISE EXCEPTION 'inspections: every change to an inspection appends an event';
    END IF;
    IF NOT EXISTS (
           SELECT 1 FROM inspection_events
           WHERE inspection_id = NEW.id AND sequence = NEW.last_sequence AND hash = NEW.last_hash
       )
       OR EXISTS (
           SELECT 1 FROM inspection_events
           WHERE inspection_id = NEW.id AND sequence > NEW.last_sequence
       ) THEN
        RAISE EXCEPTION 'inspections: the head must name the last event';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_CHAINED_EVENT = """
CREATE FUNCTION portorium_chain_inspection_event() RETURNS trigger AS $$
BEGIN
    IF (SELECT status FROM inspections WHERE id = NEW.inspection_id) = 'signed' THEN
        RAISE EXCEPTION 'inspection_events: a signed inspection takes no event';
    END IF;
    IF NEW.sequence = 1 THEN
        IF NEW.previous_hash IS DISTINCT FROM repeat('0', 64) THEN
            RAISE EXCEPTION 'inspection_events: the first event follows no other';
        END IF;
    ELSIF NOT EXISTS (
        SELECT 1 FROM inspection_events
        WHERE inspection_id = NEW.inspection_id
          AND sequence = NEW.sequence - 1
          AND hash = NEW.previous_hash
    ) THEN
        RAISE EXCEPTION 'inspection_events: an event follows the last one and names its hash';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_FUNCTIONS = (
    ("portorium_inspection_created_open", _CREATED_OPEN),
    ("portorium_protect_inspection", _PROTECT_INSPECTION),
    ("portorium_chain_inspection_event", _CHAINED_EVENT),
)

# (trigger name, table, events, FOR EACH, function)
_TRIGGERS = (
    ("inspections_created_open", "inspections", "INSERT", "ROW", _FUNCTIONS[0][0]),
    ("inspections_protected", "inspections", "UPDATE", "ROW", _FUNCTIONS[1][0]),
    ("inspections_no_delete", "inspections", "DELETE", "ROW", _REFUSE),
    ("inspections_no_truncate", "inspections", "TRUNCATE", "STATEMENT", _REFUSE),
    ("inspection_events_chained", "inspection_events", "INSERT", "ROW", _FUNCTIONS[2][0]),
    (
        "inspection_events_no_update_or_delete",
        "inspection_events",
        "UPDATE OR DELETE",
        "ROW",
        _REFUSE,
    ),
    ("inspection_events_no_truncate", "inspection_events", "TRUNCATE", "STATEMENT", _REFUSE),
)

# CHECK constraints hold even with the triggers switched off.
_CHECKS = (
    ("inspections", "status", "status IN ('open', 'paused', 'pending_external', 'signed')"),
    ("inspections", "closed", "closed_at IS NULL OR status = 'signed'"),
    ("inspections", "sequence", "last_sequence >= 0"),
    ("inspection_events", "sequence", "sequence >= 1"),
)


def _create_tables() -> None:
    op.create_table(
        "inspections",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("decision_id", sa.String(36), nullable=False),
        sa.Column("controlling_decision_id", sa.String(36), nullable=False),
        sa.Column("declaration_id", sa.String(64), nullable=False),
        sa.Column("declaration_version", sa.Integer(), nullable=False),
        sa.Column("office", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("owner", _SUBJECT, nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("taxonomy_version", sa.Integer(), nullable=False),
        sa.Column("settings_version", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.Column("last_hash", _HASH, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["decision_id"], ["decisions.id"], name="fk_inspections_decision"),
        sa.ForeignKeyConstraint(
            ["controlling_decision_id"],
            ["decisions.id"],
            name="fk_inspections_controlling_decision",
        ),
    )
    op.create_table(
        "inspection_events",
        sa.Column("inspection_id", sa.String(36), nullable=False),
        sa.Column("sequence", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", _JSON, nullable=False),
        sa.Column("actor", _SUBJECT, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_hash", _HASH, nullable=False),
        sa.Column("hash", _HASH, nullable=False),
        sa.PrimaryKeyConstraint("inspection_id", "sequence"),
        sa.ForeignKeyConstraint(
            ["inspection_id"], ["inspections.id"], name="fk_inspection_events_inspection"
        ),
    )


def _create_indexes() -> None:
    op.create_index(
        "uq_inspections_declaration_unsigned",
        "inspections",
        ["declaration_id"],
        unique=True,
        postgresql_where=_UNSIGNED,
        sqlite_where=_UNSIGNED,
    )
    op.create_index(
        "ix_inspections_declaration", "inspections", ["declaration_id", "declaration_version"]
    )
    op.create_index("ix_inspections_status_opened", "inspections", ["status", "opened_at"])
    op.create_index(
        "ix_decisions_controlled",
        "decisions",
        ["decided_at"],
        postgresql_where=_CONTROLLED,
        sqlite_where=_CONTROLLED,
    )


# The waiting list reads decisions with a control outcome, oldest first, at one office. Most
# decisions have no control (control type 'none'), so partial indexes leave them out. On
# PostgreSQL an expression index on the declaration's office serves the list of one office; it
# is not mapped on the model, as autogenerate does not compare expression indexes.
_WAITING_AT_AN_OFFICE = (
    "CREATE INDEX ix_decisions_controlled_office ON decisions "
    "((declaration ->> 'office'), decided_at) WHERE control_type <> 'none'"
)


def _create_postgresql_guards() -> None:
    op.execute(_WAITING_AT_AN_OFFICE)
    for _, function in _FUNCTIONS:
        op.execute(function)
    for name, table, events, scope, function_name in _TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} "
            f"FOR EACH {scope} EXECUTE FUNCTION {function_name}()"
        )
    for table, name, condition in _CHECKS:
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_{name} CHECK ({condition})")


def _drop_postgresql_guards() -> None:
    for table, name, _ in _CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_{name}")
    for name, table, *_ in _TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON {table}")
    for function_name, _ in _FUNCTIONS:
        op.execute(f"DROP FUNCTION {function_name}()")
    op.execute("DROP INDEX ix_decisions_controlled_office")


def upgrade() -> None:
    _create_tables()
    _create_indexes()
    if op.get_bind().dialect.name == "postgresql":
        _create_postgresql_guards()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _drop_postgresql_guards()
    op.drop_table("inspection_events")
    op.drop_table("inspections")
    op.drop_index("ix_decisions_controlled", "decisions")
