"""Signed inspection reports.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_HASH = sa.String(64)
_REFUSE = "portorium_refuse_change"
"""Created by 0001."""
_RESULTS = "'compliant', 'irregularity', 'inconclusive', 'not_performed'"

# PostgreSQL triggers, in the style of 0001 to 0005. A report is written once, in the transaction
# that signs its inspection, and never changed or removed. It is written while its inspection is
# not yet signed, by the inspection's owner, names the inspection's ``signed`` event as its head
# (that event names the report, and was written when the report says it was signed), is of what
# the inspection was opened on, and is the next revision of its declaration, superseding the
# last. At commit,
# its inspection must be signed at that head: a deferred constraint trigger, so "signed in the
# same transaction" holds whatever the order of the statements in between. The inspection, in
# turn, moves to signed only from open, with closed_at, once its report exists at the same head.
# A role that owns the tables can still remove the triggers; see SECURITY.md.

_REPORT_WRITTEN_AS_SIGNED = """
CREATE FUNCTION portorium_report_written_as_signed() RETURNS trigger AS $$
DECLARE
    signed inspections%ROWTYPE;
    previous inspection_reports%ROWTYPE;
BEGIN
    SELECT * INTO signed FROM inspections WHERE id = NEW.inspection_id;
    IF NOT FOUND OR signed.status = 'signed' THEN
        RAISE EXCEPTION 'inspection_reports: a report is written as its inspection is signed';
    END IF;
    IF (signed.declaration_id, signed.declaration_version, signed.decision_id,
        signed.controlling_decision_id, signed.office)
       IS DISTINCT FROM
       (NEW.declaration_id, NEW.declaration_version, NEW.decision_id,
        NEW.controlling_decision_id, NEW.office) THEN
        RAISE EXCEPTION 'inspection_reports: a report is of what its inspection was opened on';
    END IF;
    IF signed.owner IS DISTINCT FROM NEW.signed_by THEN
        RAISE EXCEPTION 'inspection_reports: a report is signed by the owner of its inspection';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM inspection_events
        WHERE inspection_id = NEW.inspection_id AND sequence = NEW.last_sequence
          AND hash = NEW.last_hash AND kind = 'signed'
          AND payload ->> 'report_id' = NEW.id AND at = NEW.signed_at
    ) THEN
        RAISE EXCEPTION 'inspection_reports: a report names the event that signs its inspection';
    END IF;
    SELECT * INTO previous FROM inspection_reports
    WHERE declaration_id = NEW.declaration_id ORDER BY revision DESC LIMIT 1;
    IF NEW.revision IS DISTINCT FROM coalesce(previous.revision, 0) + 1
       OR NEW.supersedes IS DISTINCT FROM previous.id THEN
        RAISE EXCEPTION 'inspection_reports: a report is the next revision and supersedes the last';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_INSPECTION_SIGNED_WITH_IT = """
CREATE FUNCTION portorium_report_inspection_signed() RETURNS trigger AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM inspections
        WHERE id = NEW.inspection_id AND status = 'signed'
          AND last_sequence = NEW.last_sequence AND last_hash = NEW.last_hash
    ) THEN
        RAISE EXCEPTION 'inspection_reports: its inspection is signed with it, at its head';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

_SIGNED_WITH_REPORT = """
CREATE FUNCTION portorium_inspection_signed_with_report() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'signed' AND OLD.status IS DISTINCT FROM 'signed' THEN
        IF OLD.status IS DISTINCT FROM 'open' OR NEW.closed_at IS NULL OR NOT EXISTS (
            SELECT 1 FROM inspection_reports
            WHERE inspection_id = NEW.id
              AND last_sequence = NEW.last_sequence AND last_hash = NEW.last_hash
        ) THEN
            RAISE EXCEPTION 'inspections: an open inspection is signed with its report';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_FUNCTIONS = (
    ("portorium_report_written_as_signed", _REPORT_WRITTEN_AS_SIGNED),
    ("portorium_report_inspection_signed", _INSPECTION_SIGNED_WITH_IT),
    ("portorium_inspection_signed_with_report", _SIGNED_WITH_REPORT),
)

# (trigger name, table, events, FOR EACH, function)
_TRIGGERS = (
    (
        "inspection_reports_written_as_signed",
        "inspection_reports",
        "INSERT",
        "ROW",
        _FUNCTIONS[0][0],
    ),
    (
        "inspection_reports_no_update_or_delete",
        "inspection_reports",
        "UPDATE OR DELETE",
        "ROW",
        _REFUSE,
    ),
    ("inspection_reports_no_truncate", "inspection_reports", "TRUNCATE", "STATEMENT", _REFUSE),
    ("inspections_signed_with_report", "inspections", "UPDATE", "ROW", _FUNCTIONS[2][0]),
)
_DEFERRED = "inspection_reports_inspection_signed"
"""A constraint trigger, checked at commit."""

# CHECK constraints hold even with the triggers switched off.
_CHECKS = (
    ("inspection_reports", "revision", "revision >= 1"),
    ("inspection_reports", "supersedes", "(revision = 1) = (supersedes IS NULL)"),
    ("inspection_reports", "result", f"result IN ({_RESULTS})"),
    ("inspection_reports", "head", "last_sequence >= 2"),
    ("inspection_reports", "builder", "report_builder_version >= 1"),
    ("inspections", "signed_closed", "status <> 'signed' OR closed_at IS NOT NULL"),
)


def _create_table() -> None:
    op.create_table(
        "inspection_reports",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("inspection_id", sa.String(36), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("supersedes", sa.String(36), nullable=True),
        sa.Column("declaration_id", sa.String(64), nullable=False),
        sa.Column("declaration_version", sa.Integer(), nullable=False),
        sa.Column("decision_id", sa.String(36), nullable=False),
        sa.Column("controlling_decision_id", sa.String(36), nullable=False),
        sa.Column("office", sa.String(64), nullable=False),
        sa.Column("result", sa.String(24), nullable=False),
        sa.Column("intelligence_category", sa.String(41), nullable=True),
        sa.Column("signed_by", sa.String(256), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_sequence", sa.Integer(), nullable=False),
        sa.Column("last_hash", _HASH, nullable=False),
        sa.Column("frozen_inputs", _JSON, nullable=False),
        sa.Column("frozen_inputs_sha256", _HASH, nullable=False),
        sa.Column("report_builder_version", sa.Integer(), nullable=False),
        sa.Column("report_sha256", _HASH, nullable=False),
        sa.Column("key_id", sa.String(128), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["inspection_id"], ["inspections.id"], name="fk_inspection_reports_inspection"
        ),
        sa.ForeignKeyConstraint(
            ["supersedes"], ["inspection_reports.id"], name="fk_inspection_reports_supersedes"
        ),
        sa.ForeignKeyConstraint(
            ["decision_id"], ["decisions.id"], name="fk_inspection_reports_decision"
        ),
        sa.ForeignKeyConstraint(
            ["controlling_decision_id"],
            ["decisions.id"],
            name="fk_inspection_reports_controlling_decision",
        ),
        sa.UniqueConstraint("inspection_id", name="uq_inspection_reports_inspection"),
        sa.UniqueConstraint("declaration_id", "revision", name="uq_inspection_reports_revision"),
    )
    op.create_index("ix_inspection_reports_signed_at", "inspection_reports", ["signed_at"])


def _create_postgresql_guards() -> None:
    for _, function in _FUNCTIONS:
        op.execute(function)
    for name, table, events, scope, function_name in _TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} "
            f"FOR EACH {scope} EXECUTE FUNCTION {function_name}()"
        )
    op.execute(
        f"CREATE CONSTRAINT TRIGGER {_DEFERRED} AFTER INSERT ON inspection_reports "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
        f"EXECUTE FUNCTION {_FUNCTIONS[1][0]}()"
    )
    for table, name, condition in _CHECKS:
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_{name} CHECK ({condition})")


def _drop_postgresql_guards() -> None:
    for table, name, _ in _CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_{name}")
    op.execute(f"DROP TRIGGER {_DEFERRED} ON inspection_reports")
    for name, table, *_ in _TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON {table}")
    for function_name, _ in _FUNCTIONS:
        op.execute(f"DROP FUNCTION {function_name}()")


def upgrade() -> None:
    _create_table()
    if op.get_bind().dialect.name == "postgresql":
        _create_postgresql_guards()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _drop_postgresql_guards()
    op.drop_index("ix_inspection_reports_signed_at", "inspection_reports")
    op.drop_table("inspection_reports")
