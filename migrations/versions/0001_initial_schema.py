"""Initial schema: rules, policies, decisions, plugins and the audit log.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_SUBJECT = sa.String(256)
_CODE = sa.String(32)
_HASH = sa.String(64)
_GENESIS_HASH = "0" * 64

_LIVE = sa.text("status IN ('active', 'paused')")
_OPEN = sa.text("status IN ('draft', 'in_review')")
_ACTIVE = sa.text("status = 'active'")

# PostgreSQL triggers. They make the database refuse what the application
# never does: changing or removing history. That stops a bug, a careless
# statement or an injected query running as the service's role. It does NOT
# stop a role that owns these tables: an owner can disable or drop the
# triggers, and then rewrite the rows and the (unkeyed) audit chain so that
# they agree again. Run migrations as an owner role and the service as a
# separate role with only the grants it needs; see SECURITY.md.

_REFUSE = """
CREATE FUNCTION portorium_refuse_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql
"""

_PROTECT_RULE_VERSION = """
CREATE FUNCTION portorium_protect_rule_version() RETURNS trigger AS $$
BEGIN
    IF (NEW.rule_id, NEW.version, NEW.created_by, NEW.created_at)
       IS DISTINCT FROM (OLD.rule_id, OLD.version, OLD.created_by, OLD.created_at) THEN
        RAISE EXCEPTION 'rule_versions: the identity and author of a version cannot change';
    END IF;
    IF OLD.status <> 'draft' AND NEW.status = 'draft' THEN
        RAISE EXCEPTION 'rule_versions: a version that has left draft cannot return to it';
    END IF;
    IF OLD.status <> 'draft' AND (
        NEW.title, NEW.hypothesis, NEW.expression, NEW.channel, NEW.control_type,
        NEW.mandatory, NEW.valid_from, NEW.valid_until, NEW.scope_offices,
        NEW.scope_flows, NEW.legal_basis, NEW.tags
    ) IS DISTINCT FROM (
        OLD.title, OLD.hypothesis, OLD.expression, OLD.channel, OLD.control_type,
        OLD.mandatory, OLD.valid_from, OLD.valid_until, OLD.scope_offices,
        OLD.scope_flows, OLD.legal_basis, OLD.tags
    ) THEN
        RAISE EXCEPTION 'rule_versions: the content of a version is frozen once it leaves draft';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_PROTECT_POLICY_VERSION = """
CREATE FUNCTION portorium_protect_policy_version() RETURNS trigger AS $$
BEGIN
    IF (NEW.version, NEW.document, NEW.created_by, NEW.created_at)
       IS DISTINCT FROM (OLD.version, OLD.document, OLD.created_by, OLD.created_at) THEN
        RAISE EXCEPTION 'policy_versions: a policy document and its author cannot change';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql
"""

_FUNCTIONS = (
    "portorium_refuse_change",
    "portorium_protect_rule_version",
    "portorium_protect_policy_version",
)

# (trigger name, table, events, FOR EACH, function)
_TRIGGERS = (
    ("audit_log_no_update_or_delete", "audit_log", "UPDATE OR DELETE", "ROW", _FUNCTIONS[0]),
    ("audit_log_no_truncate", "audit_log", "TRUNCATE", "STATEMENT", _FUNCTIONS[0]),
    ("decisions_no_update_or_delete", "decisions", "UPDATE OR DELETE", "ROW", _FUNCTIONS[0]),
    ("decisions_no_truncate", "decisions", "TRUNCATE", "STATEMENT", _FUNCTIONS[0]),
    ("rule_versions_no_delete", "rule_versions", "DELETE", "ROW", _FUNCTIONS[0]),
    ("rule_versions_no_truncate", "rule_versions", "TRUNCATE", "STATEMENT", _FUNCTIONS[0]),
    ("rule_versions_frozen_content", "rule_versions", "UPDATE", "ROW", _FUNCTIONS[1]),
    ("policy_versions_no_delete", "policy_versions", "DELETE", "ROW", _FUNCTIONS[0]),
    ("policy_versions_no_truncate", "policy_versions", "TRUNCATE", "STATEMENT", _FUNCTIONS[0]),
    ("policy_versions_frozen_document", "policy_versions", "UPDATE", "ROW", _FUNCTIONS[2]),
)


def _create_postgresql_guards() -> None:
    for function in (_REFUSE, _PROTECT_RULE_VERSION, _PROTECT_POLICY_VERSION):
        op.execute(function)
    for name, table, events, scope, function in _TRIGGERS:
        op.execute(
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} "
            f"FOR EACH {scope} EXECUTE FUNCTION {function}()"
        )


def _drop_postgresql_guards() -> None:
    for name, table, *_ in _TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON {table}")
    for function in _FUNCTIONS:
        op.execute(f"DROP FUNCTION {function}()")


def _timestamp() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _create_rule_versions() -> None:
    op.create_table(
        "rule_versions",
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("expression", _JSON, nullable=False),
        sa.Column("channel", _CODE, nullable=False),
        sa.Column("control_type", _CODE, nullable=False),
        sa.Column("mandatory", sa.Boolean(), nullable=False),
        sa.Column("valid_from", _timestamp(), nullable=False),
        sa.Column("valid_until", _timestamp(), nullable=True),
        sa.Column("scope_offices", _JSON, nullable=False),
        sa.Column("scope_flows", _JSON, nullable=False),
        sa.Column("legal_basis", sa.Text(), nullable=True),
        sa.Column("tags", _JSON, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", _SUBJECT, nullable=False),
        sa.Column("created_at", _timestamp(), nullable=False),
        sa.Column("submitted_by", _SUBJECT, nullable=True),
        sa.Column("submitted_at", _timestamp(), nullable=True),
        sa.Column("reviewed_by", _SUBJECT, nullable=True),
        sa.Column("reviewed_at", _timestamp(), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("rule_id", "version"),
        sa.CheckConstraint("mandatory OR valid_until IS NOT NULL", name="ck_rule_versions_expiry"),
    )
    op.create_index("ix_rule_versions_status", "rule_versions", ["status"])
    op.create_index(
        "uq_rule_versions_live",
        "rule_versions",
        ["rule_id"],
        unique=True,
        postgresql_where=_LIVE,
        sqlite_where=_LIVE,
    )
    op.create_index(
        "uq_rule_versions_open",
        "rule_versions",
        ["rule_id"],
        unique=True,
        postgresql_where=_OPEN,
        sqlite_where=_OPEN,
    )


def _create_policy_versions() -> None:
    op.create_table(
        "policy_versions",
        sa.Column("version", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document", _JSON, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_by", _SUBJECT, nullable=False),
        sa.Column("created_at", _timestamp(), nullable=False),
        sa.Column("reviewed_by", _SUBJECT, nullable=True),
        sa.Column("reviewed_at", _timestamp(), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("version"),
    )
    op.create_index(
        "uq_policy_versions_active",
        "policy_versions",
        ["status"],
        unique=True,
        postgresql_where=_ACTIVE,
        sqlite_where=_ACTIVE,
    )


def _create_decisions() -> None:
    op.create_table(
        "decisions",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("declaration_id", sa.String(64), nullable=False),
        sa.Column("declaration_version", sa.Integer(), nullable=False),
        sa.Column("declaration", _JSON, nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("channel", _CODE, nullable=False),
        sa.Column("control_type", _CODE, nullable=False),
        sa.Column("baseline_channel", _CODE, nullable=False),
        sa.Column("baseline_control_type", _CODE, nullable=False),
        sa.Column("result", _JSON, nullable=False),
        sa.Column("evaluated_rules", _JSON, nullable=False),
        sa.Column("plugin_calls", _JSON, nullable=False),
        sa.Column("seed_id", sa.String(64), nullable=False),
        sa.Column("engine_version", sa.String(32), nullable=False),
        sa.Column("decided_at", _timestamp(), nullable=False),
        sa.Column("requested_by", _SUBJECT, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "declaration_id", "declaration_version", name="uq_decisions_declaration_version"
        ),
    )


def _create_plugins() -> None:
    op.create_table(
        "plugins",
        sa.Column("id", sa.String(63), nullable=False),
        sa.Column("manifest", _JSON, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("registered_by", _SUBJECT, nullable=False),
        sa.Column("registered_at", _timestamp(), nullable=False),
        sa.Column("updated_at", _timestamp(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def _create_audit_log() -> None:
    op.create_table(
        "audit_log",
        sa.Column("seq", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("occurred_at", _timestamp(), nullable=False),
        sa.Column("actor", _SUBJECT, nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.String(128), nullable=False),
        sa.Column("details", _JSON, nullable=False),
        sa.Column("prev_hash", _HASH, nullable=False),
        sa.Column("hash", _HASH, nullable=False),
        sa.PrimaryKeyConstraint("seq"),
    )
    op.create_index("ix_audit_log_entity", "audit_log", ["entity_type", "entity_id"])
    head = op.create_table(
        "audit_head",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False),
        sa.Column("last_hash", _HASH, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    # Created here so the first two writers lock one existing row instead of
    # racing to insert it.
    op.bulk_insert(head, [{"id": 1, "last_seq": 0, "last_hash": _GENESIS_HASH}])


def upgrade() -> None:
    _create_rule_versions()
    _create_policy_versions()
    _create_decisions()
    _create_plugins()
    _create_audit_log()
    if op.get_bind().dialect.name == "postgresql":
        _create_postgresql_guards()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _drop_postgresql_guards()
    for table in ("audit_head", "audit_log", "plugins", "decisions", "policy_versions"):
        op.drop_table(table)
    op.drop_table("rule_versions")
