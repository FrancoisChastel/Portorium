"""Deployment settings versions.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_SUBJECT = sa.String(256)
_ACTIVE = sa.text("status = 'active'")

# PostgreSQL triggers, as in 0002 for taxonomy versions: the database refuses what
# the application never does. A settings version is never removed. Its identity,
# author and document never change, not even in draft, since there is no route
# that edits a draft. Its status only moves forward (draft to active or rejected,
# active to superseded), and its review is written once, by the move out of draft.
# A role that owns the table can still remove the triggers; see SECURITY.md.

_PROTECT_SETTINGS_VERSION = """
CREATE FUNCTION portorium_protect_settings_version() RETURNS trigger AS $$
DECLARE
    reviewed boolean := OLD.status = 'draft' AND NEW.status IN ('active', 'rejected');
BEGIN
    IF (NEW.version, NEW.document, NEW.created_by, NEW.created_at)
       IS DISTINCT FROM (OLD.version, OLD.document, OLD.created_by, OLD.created_at) THEN
        RAISE EXCEPTION
            'settings_versions: the identity, document and author of a version cannot change';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status
       AND NOT reviewed
       AND NOT (OLD.status = 'active' AND NEW.status = 'superseded') THEN
        RAISE EXCEPTION 'settings_versions: status cannot change from % to %',
            OLD.status, NEW.status;
    END IF;
    IF (NEW.reviewed_by, NEW.reviewed_at, NEW.review_comment)
       IS DISTINCT FROM (OLD.reviewed_by, OLD.reviewed_at, OLD.review_comment)
       AND NOT reviewed THEN
        RAISE EXCEPTION
            'settings_versions: a review is recorded once, when a draft is approved or rejected';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_FUNCTION = "portorium_protect_settings_version"
_REFUSE = "portorium_refuse_change"
"""Created by 0001."""

# (trigger name, events, FOR EACH, function)
_TRIGGERS = (
    ("settings_versions_no_delete", "DELETE", "ROW", _REFUSE),
    ("settings_versions_no_truncate", "TRUNCATE", "STATEMENT", _REFUSE),
    ("settings_versions_frozen_document", "UPDATE", "ROW", _FUNCTION),
)


def _create_postgresql_guards() -> None:
    op.execute(_PROTECT_SETTINGS_VERSION)
    for name, events, scope, function in _TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {events} ON settings_versions "
            f"FOR EACH {scope} EXECUTE FUNCTION {function}()"
        )


def _drop_postgresql_guards() -> None:
    for name, *_ in _TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON settings_versions")
    op.execute(f"DROP FUNCTION {_FUNCTION}()")


def upgrade() -> None:
    op.create_table(
        "settings_versions",
        sa.Column("version", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document", _JSON, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", _SUBJECT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", _SUBJECT, nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("version"),
    )
    op.create_index(
        "uq_settings_versions_active",
        "settings_versions",
        ["status"],
        unique=True,
        postgresql_where=_ACTIVE,
        sqlite_where=_ACTIVE,
    )
    if op.get_bind().dialect.name == "postgresql":
        _create_postgresql_guards()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _drop_postgresql_guards()
    op.drop_table("settings_versions")
