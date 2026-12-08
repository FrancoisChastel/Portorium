"""Declarations amended after a control channel: a detection for analysts.

A declarant who sees a declaration sent to a control can amend it: into a segment with a lower
sampling rate, which can unselect the new version, or out of what a rule tests. Statistics keep a
selected declaration in the control group at its first selected version whatever comes later (see
``control_group``), but the amendment itself is worth an analyst's look. This lists, as of
``as_of``, every declaration with a version decided after an earlier version received a control
channel, meaning any channel but its policy's default.

It only reads; it changes nothing.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import ColumnElement, Subquery, and_, func, or_, select
from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.decisions.policy_orm import PolicyVersion
from portorium.index.orm import DecisionFact

_SHOWN = ("declaration_version", "decided_at", "channel", "segment", "selected")


@dataclass(frozen=True, slots=True)
class AmendedAfterControl:
    """The first version that received a control channel, and the latest version decided after
    it."""

    declaration_id: str
    earlier_version: int
    earlier_decided_at: datetime
    earlier_channel: str
    earlier_segment: str
    earlier_selected: bool
    later_version: int
    later_decided_at: datetime
    later_channel: str
    later_segment: str
    later_selected: bool


def _controlled(session: Session) -> ColumnElement[bool] | None:
    """Facts whose channel is not the default channel of the policy they were decided under."""
    versions_by_default: dict[str, list[int]] = defaultdict(list)
    for version, document in session.execute(select(PolicyVersion.version, PolicyVersion.document)):
        versions_by_default[PolicyDocument.model_validate(document).channels[0]].append(version)
    if not versions_by_default:
        return None
    return or_(
        *(
            and_(DecisionFact.policy_version.in_(versions), DecisionFact.channel != default)
            for default, versions in versions_by_default.items()
        )
    )


def _ranked(condition: ColumnElement[bool], *, latest: bool) -> Subquery:
    """One fact per declaration among those meeting ``condition``: its first, or its latest."""
    facts = DecisionFact
    order = (facts.decided_at, facts.declaration_version)
    rank = func.row_number().over(
        partition_by=facts.declaration_id,
        order_by=[column.desc() for column in order] if latest else list(order),
    )
    shown = [getattr(facts, name) for name in _SHOWN]
    ranked = select(facts.declaration_id, *shown, rank.label("rank")).where(condition).subquery()
    return select(ranked).where(ranked.c.rank == 1).subquery()


def amended_after_control(session: Session, as_of: datetime) -> list[AmendedAfterControl]:
    """One row per declaration amended after a control channel, by declaration id."""
    controlled = _controlled(session)
    if controlled is None:
        return []
    facts = DecisionFact
    earlier = _ranked(and_(facts.decided_at <= as_of, controlled), latest=False)
    after_it = select(earlier.c.decided_at).where(earlier.c.declaration_id == facts.declaration_id)
    later = _ranked(
        and_(facts.decided_at <= as_of, facts.decided_at > after_it.scalar_subquery()),
        latest=True,
    )
    statement = (
        select(
            earlier.c.declaration_id,
            *(earlier.c[name] for name in _SHOWN),
            *(later.c[name] for name in _SHOWN),
        )
        .join(later, later.c.declaration_id == earlier.c.declaration_id)
        .order_by(earlier.c.declaration_id)
    )
    return [AmendedAfterControl(*row) for row in session.execute(statement)]
