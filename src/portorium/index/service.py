"""Write a decision's index rows, and check them against the stored decision.

The rows are written in the transaction that stores the decision, so a decision and its index
commit or roll back together. Verification derives the rows again from the stored decision and
reports every table whose rows differ.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, fields
from typing import Any

from pydantic import ValidationError
from sqlalchemy import insert, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from portorium.decisions.binding import Difference
from portorium.decisions.orm import Decision
from portorium.decisions.policy import PolicyDocument, SignalThreshold
from portorium.decisions.policy_orm import PolicyVersion
from portorium.index.orm import DecisionFact, DecisionRuleHit, DecisionSignalScore, RuleSet
from portorium.index.rows import (
    FactRow,
    IndexRows,
    RuleHitRow,
    RuleSetRow,
    SignalScoreRow,
    index_rows,
)

COMPONENT = "index"


def _insert_rule_set(session: Session, rule_set: RuleSetRow) -> None:
    """Many decisions share a rule set and two may insert it at once: the later insert waits for
    the earlier one and then does nothing, rather than failing the decision."""
    dialect = session.get_bind().dialect.name
    statement = postgresql.insert(RuleSet) if dialect == "postgresql" else sqlite.insert(RuleSet)
    session.execute(
        statement.values(asdict(rule_set)).on_conflict_do_nothing(index_elements=[RuleSet.id])
    )


def write_index(
    session: Session, decision: Decision, thresholds: Sequence[SignalThreshold]
) -> None:
    """Insert the index rows of a decision that has just been flushed."""
    rows = index_rows(decision, thresholds)
    _insert_rule_set(session, rows.rule_set)
    session.execute(insert(DecisionFact), [asdict(rows.fact)])
    if rows.rule_hits:
        session.execute(insert(DecisionRuleHit), [asdict(hit) for hit in rows.rule_hits])
    if rows.signal_scores:
        session.execute(
            insert(DecisionSignalScore), [asdict(score) for score in rows.signal_scores]
        )


def _columns(row_type: type[Any], stored: object | None) -> dict[str, Any] | None:
    """A stored row as the plain values of the row type it should equal."""
    if stored is None:
        return None
    return {field.name: getattr(stored, field.name) for field in fields(row_type)}


def _stored_pairs(session: Session, expected: IndexRows) -> list[tuple[str, Any, Any]]:
    decision_id = expected.fact.decision_id
    hits = session.execute(
        select(DecisionRuleHit)
        .where(DecisionRuleHit.decision_id == decision_id)
        .order_by(DecisionRuleHit.rule_id, DecisionRuleHit.version)
    ).scalars()
    scores = session.execute(
        select(DecisionSignalScore)
        .where(DecisionSignalScore.decision_id == decision_id)
        .order_by(DecisionSignalScore.position)
    ).scalars()
    return [
        (
            "rule_set",
            _columns(RuleSetRow, session.get(RuleSet, expected.rule_set.id)),
            asdict(expected.rule_set),
        ),
        (
            "decision_facts",
            _columns(FactRow, session.get(DecisionFact, decision_id)),
            asdict(expected.fact),
        ),
        (
            "decision_rule_hits",
            [_columns(RuleHitRow, hit) for hit in hits],
            [asdict(hit) for hit in expected.rule_hits],
        ),
        (
            "decision_signal_scores",
            [_columns(SignalScoreRow, score) for score in scores],
            [asdict(score) for score in expected.signal_scores],
        ),
    ]


def _expected(session: Session, decision: Decision) -> IndexRows | None:
    policy = session.get(PolicyVersion, decision.policy_version)
    if policy is None:
        return None
    try:
        thresholds = PolicyDocument.model_validate(policy.document).signal_thresholds
        return index_rows(decision, thresholds)
    except (ValidationError, AttributeError, KeyError, TypeError):
        return None


def index_differences(session: Session, decision: Decision) -> list[Difference]:
    """Every index table whose rows for ``decision`` are not exactly ``index_rows(decision)``.

    ``stored`` is what the table holds, ``recomputed`` what the stored decision gives.
    """
    expected = _expected(session, decision)
    if expected is None:
        return [Difference(field=f"{COMPONENT}.inputs", stored="unreadable", recomputed=None)]
    return [
        Difference(field=f"{COMPONENT}.{table}", stored=stored, recomputed=again)
        for table, stored, again in _stored_pairs(session, expected)
        if stored != again
    ]
