"""Decision index, backfilled from the decisions already stored.

Revision ID: 0004
Revises: 0003

The upgrade derives the index rows of every stored decision, in batches of ``BATCH_SIZE``, with a
frozen copy of version 1 of ``portorium.index.rows.index_rows``: a released migration must give
the same rows whatever the application code becomes. ``tests/unit/test_index_backfill.py`` checks
that this copy and the live writer give identical rows. Secondary indexes are built after the
load. A decision that cannot be read stops the upgrade with a message naming it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_HASH = sa.String(64)
_CODE = sa.String(32)
_REFUSE = "portorium_refuse_change"
"""Created by 0001."""

INDEX_TABLES = ("rule_sets", "decision_facts", "decision_rule_hits", "decision_signal_scores")
BATCH_SIZE = 1000
_INDEX_VERSION = 1

# (name, table, columns, partial condition)
_SECONDARY_INDEXES: tuple[tuple[str, str, list[str], str | None], ...] = (
    ("ix_decision_facts_decided_at", "decision_facts", ["decided_at"], None),
    ("ix_decision_facts_segment", "decision_facts", ["segment"], None),
    (
        "ix_decision_facts_declaration",
        "decision_facts",
        ["declaration_id", "declaration_version"],
        None,
    ),
    (
        "ix_decision_facts_selected",
        "decision_facts",
        ["declaration_id", "declaration_version", "decided_at"],
        "selected",
    ),
    ("ix_decision_rule_hits_rule", "decision_rule_hits", ["rule_id", "version"], None),
    ("ix_decision_signal_scores_signal", "decision_signal_scores", ["signal"], None),
)


def _timestamp() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def _fact_id(table: str) -> list[Any]:
    return [
        sa.Column("decision_id", sa.String(36), nullable=False),
        sa.ForeignKeyConstraint(
            ["decision_id"], ["decision_facts.decision_id"], name=f"fk_{table}_fact"
        ),
    ]


def _create_rule_set_and_fact_tables() -> None:
    op.create_table(
        "rule_sets",
        sa.Column("id", _HASH, nullable=False),
        sa.Column("rules", _JSON, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "decision_facts",
        sa.Column("decision_id", sa.String(36), nullable=False),
        sa.Column("declaration_id", sa.String(64), nullable=False),
        sa.Column("declaration_version", sa.Integer(), nullable=False),
        sa.Column("decided_at", _timestamp(), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("rule_set_id", _HASH, nullable=False),
        sa.Column("segment", sa.Text(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("selected", sa.Boolean(), nullable=False),
        sa.Column("baseline_channel", _CODE, nullable=False),
        sa.Column("baseline_control_type", _CODE, nullable=False),
        sa.Column("channel", _CODE, nullable=False),
        sa.Column("control_type", _CODE, nullable=False),
        sa.Column("basis_layer", sa.String(16), nullable=False),
        sa.Column("index_version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("decision_id"),
        sa.ForeignKeyConstraint(
            ["decision_id"], ["decisions.id"], name="fk_decision_facts_decision"
        ),
        sa.ForeignKeyConstraint(
            ["rule_set_id"], ["rule_sets.id"], name="fk_decision_facts_rule_set"
        ),
    )


def _create_hit_and_score_tables() -> None:
    op.create_table(
        "decision_rule_hits",
        *_fact_id("decision_rule_hits"),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("channel", _CODE, nullable=False),
        sa.Column("control_type", _CODE, nullable=False),
        sa.Column("mandatory", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("decision_id", "rule_id", "version"),
    )
    op.create_table(
        "decision_signal_scores",
        *_fact_id("decision_signal_scores"),
        sa.Column("position", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("plugin_id", sa.String(63), nullable=False),
        sa.Column("signal", sa.String(127), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("call_status", sa.String(32), nullable=True),
        sa.Column("threshold_met", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("decision_id", "position"),
    )


def _create_secondary_indexes() -> None:
    for name, table, columns, condition in _SECONDARY_INDEXES:
        where = None if condition is None else sa.text(condition)
        op.create_index(name, table, columns, postgresql_where=where, sqlite_where=where)


# PostgreSQL triggers, as for decisions in 0001: every table here is append-only. A role that owns
# the tables can still remove the triggers; see SECURITY.md.


def _create_postgresql_guards() -> None:
    for table in INDEX_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_no_update_or_delete BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {_REFUSE}()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {_REFUSE}()"
        )


def _drop_postgresql_guards() -> None:
    for table in INDEX_TABLES:
        op.execute(f"DROP TRIGGER {table}_no_update_or_delete ON {table}")
        op.execute(f"DROP TRIGGER {table}_no_truncate ON {table}")


# --- Frozen copy of version 1 of portorium.index.rows.index_rows, on the stored JSON ----------


def _rule_set(evaluated_rules: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    members = sorted({(item["rule_id"], item["version"]) for item in evaluated_rules})
    rules = [{"rule_id": rule_id, "version": version} for rule_id, version in members]
    canonical = json.dumps(rules, sort_keys=True, separators=(",", ":"))
    return {"id": hashlib.sha256(canonical.encode("utf-8")).hexdigest(), "rules": rules}


def _met(signal: str | None, scores: Mapping[str, float], thresholds: Sequence[Any]) -> bool:
    return any(
        threshold["signal"] == signal
        and (score := scores.get(threshold["signal"])) is not None
        and score >= threshold["at_least"]
        for threshold in thresholds
    )


def _signal_scores(
    decision_id: str, result: Mapping[str, Any], calls: Sequence[Any], thresholds: Sequence[Any]
) -> list[dict[str, Any]]:
    scores: Mapping[str, float] = result["signals"]
    status = {call["plugin_id"]: call["status"] for call in calls}
    names = sorted(scores.keys() | set(result["unavailable_signals"]))
    entries: list[tuple[str, str | None]] = [(name.split(".", 1)[0], name) for name in names]
    named = {plugin_id for plugin_id, _ in entries}
    entries += [(call["plugin_id"], None) for call in calls if call["plugin_id"] not in named]
    entries.sort(key=lambda entry: (entry[0], entry[1] or ""))
    return [
        {
            "decision_id": decision_id,
            "position": position,
            "plugin_id": plugin_id,
            "signal": signal,
            "score": None if signal is None else scores.get(signal),
            "call_status": status.get(plugin_id),
            "threshold_met": _met(signal, scores, thresholds),
        }
        for position, (plugin_id, signal) in enumerate(entries)
    ]


def _fact(decision: Mapping[str, Any], rule_set_id: str) -> dict[str, Any]:
    result = decision["result"]
    draw, baseline, outcome = result["random"], result["baseline"], result["outcome"]
    return {
        "decision_id": decision["id"],
        "declaration_id": decision["declaration_id"],
        "declaration_version": decision["declaration_version"],
        "decided_at": decision["decided_at"],
        "policy_version": decision["policy_version"],
        "rule_set_id": rule_set_id,
        "segment": draw["segment"],
        "rate": draw["rate"],
        "selected": draw["selected"],
        "baseline_channel": baseline["channel"],
        "baseline_control_type": baseline["control_type"],
        "channel": outcome["channel"],
        "control_type": outcome["control_type"],
        "basis_layer": result["basis"]["layer"],
        "index_version": _INDEX_VERSION,
    }


def index_rows(decision: Mapping[str, Any], thresholds: Sequence[Any]) -> dict[str, list[Any]]:
    """The index rows of one stored decision, by table."""
    rule_set = _rule_set(decision["evaluated_rules"])
    hits = sorted(decision["result"]["rule_hits"], key=lambda hit: (hit["rule_id"], hit["version"]))
    fields = ("rule_id", "version", "channel", "control_type", "mandatory")
    return {
        "rule_sets": [rule_set],
        "decision_facts": [_fact(decision, rule_set["id"])],
        "decision_rule_hits": [
            {"decision_id": decision["id"], **{field: hit[field] for field in fields}}
            for hit in hits
        ],
        "decision_signal_scores": _signal_scores(
            decision["id"], decision["result"], decision["plugin_calls"], thresholds
        ),
    }


class UnreadableDecision(RuntimeError):
    """A stored decision whose index rows cannot be derived; the upgrade stops on it."""


def readable_index_rows(
    decision: Mapping[str, Any], thresholds: Mapping[int, Sequence[Any]]
) -> dict[str, list[Any]]:
    """``index_rows``, or a message that names the decision instead of a bare ``KeyError``."""
    decision_id, policy_version = decision["id"], decision["policy_version"]
    if policy_version not in thresholds:
        raise UnreadableDecision(
            f"Decision {decision_id} cannot be indexed: its policy version {policy_version} "
            "does not exist."
        )
    try:
        return index_rows(decision, thresholds[policy_version])
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise UnreadableDecision(
            f"Decision {decision_id} cannot be indexed: its stored result, rule references or "
            f"plugin calls are not readable ({type(error).__name__}: {error}). Check it with "
            f"POST /v1/decisions/{decision_id}/verify before upgrading."
        ) from error


# --- Backfill ------------------------------------------------------------------------------------

_DECISIONS = sa.table(
    "decisions",
    *(sa.column(name) for name in ("id", "declaration_id", "declaration_version")),
    sa.column("policy_version"),
    sa.column("decided_at", _timestamp()),
    *(sa.column(name, _JSON) for name in ("result", "evaluated_rules", "plugin_calls")),
)
_POLICIES = sa.table("policy_versions", sa.column("version"), sa.column("document", _JSON))
_TYPED = {"rules": _JSON, "decided_at": _timestamp()}


def _batches(bind: sa.Connection) -> Iterator[Sequence[sa.RowMapping]]:
    last = ""
    while True:
        statement = (
            sa.select(_DECISIONS)
            .where(_DECISIONS.c.id > last)
            .order_by(_DECISIONS.c.id)
            .limit(BATCH_SIZE)
        )
        batch = bind.execute(statement).mappings().all()
        if not batch:
            return
        yield batch
        last = batch[-1]["id"]


def _insert(bind: sa.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if rows:
        clause = sa.table(table, *(sa.column(name, _TYPED.get(name)) for name in rows[0]))
        bind.execute(sa.insert(clause), rows)


def backfill(bind: sa.Connection) -> int:
    """Write the index rows of every stored decision. Returns how many decisions were indexed."""
    thresholds = {
        row.version: row.document.get("signal_thresholds", [])
        for row in bind.execute(sa.select(_POLICIES))
    }
    seen: set[str] = set()
    indexed = 0
    for batch in _batches(bind):
        rows: dict[str, list[dict[str, Any]]] = {table: [] for table in INDEX_TABLES}
        for decision in batch:
            derived = readable_index_rows(decision, thresholds)
            for table in INDEX_TABLES:
                # A rule set is shared: it is inserted once, by the first decision that has it.
                new = [
                    row for row in derived[table] if table != "rule_sets" or row["id"] not in seen
                ]
                rows[table] += new
            seen |= {rule_set["id"] for rule_set in derived["rule_sets"]}
        for table in INDEX_TABLES:
            _insert(bind, table, rows[table])
        indexed += len(batch)
    return indexed


def upgrade() -> None:
    _create_rule_set_and_fact_tables()
    _create_hit_and_score_tables()
    if op.get_bind().dialect.name == "postgresql":
        _create_postgresql_guards()
    backfill(op.get_bind())
    _create_secondary_indexes()


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _drop_postgresql_guards()
    for table in reversed(INDEX_TABLES):
        op.drop_table(table)
