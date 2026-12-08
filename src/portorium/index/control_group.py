"""The unit of the random control group: each declaration counted once.

The draw is ``HMAC-SHA256(seed, declaration_id)``, so every version of a declaration gets the
same draw value under the same seed. A version is selected when that draw is below the rate of
*its* segment under the policy version it was decided with. An amendment that changes a field
the policy segments by (office, flow, regime, HS chapter), or a policy that changes the rate,
can therefore select one version and not another. A new seed (``seed_id``) gives a new draw.

So that an amendment cannot take a declaration out of the control group:

* a declaration is a member as of ``as_of`` if **any** of its versions decided by then was
  selected;
* it is counted once, at its **first selected version** (the lowest selected version number),
  which gives its segment, its rate and so its weight: that is the probability it was drawn with;
* its outcome is the latest inspection of the declaration, at any version, recorded by
  ``as_of``: the latest revision of its signed report, which the caller passes in
  (``reports.latest.inspected_versions``). A member without one is non-response, not clean; so is
  a member whose latest report was ``not_performed``, or inspected a version earlier than its
  first selected version, which says nothing about the version drawn. A report on a declaration
  that was never selected adds nothing.

The index does not read reports itself: the seam is a parameter, so the index stays below the
inspections and reports that depend on it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Select, Subquery, func, literal, select
from sqlalchemy.orm import Session

from portorium.index.orm import DecisionFact

InspectedVersions = Callable[[datetime], Select[str, int, str] | None]
"""Given ``as_of``, a query of ``(declaration_id, declaration_version, result)`` naming, for each
declaration inspected by ``as_of``, the version its latest inspection was of and that
inspection's result; or ``None`` when nothing is recorded. An inspection is of a declaration, and
its version is the latest version of the declaration decided when it opened. The columns must
carry those three names. It must return at most one row per declaration; should it return more,
the row of the highest version is kept. Signed reports give it
(``reports.latest.inspected_versions``)."""
NOT_PERFORMED = "not_performed"
"""The result of an inspection that was not performed: non-response, like no inspection."""


@dataclass(frozen=True, slots=True)
class ControlGroupMember:
    declaration_id: str
    declaration_version: int
    """The first selected version."""
    decision_id: str
    decided_at: datetime
    policy_version: int
    segment: str
    rate: float
    channel: str
    control_type: str
    inspected_version: int | None
    """The version of the latest inspection by ``as_of``; ``None`` is non-response."""
    result: str | None
    """That inspection's result; ``None`` is non-response."""


_COLUMNS = (
    DecisionFact.declaration_id,
    DecisionFact.declaration_version,
    DecisionFact.decision_id,
    DecisionFact.decided_at,
    DecisionFact.policy_version,
    DecisionFact.segment,
    DecisionFact.rate,
    DecisionFact.channel,
    DecisionFact.control_type,
)


def _latest(named: Select[str, int, str]) -> Subquery:
    """One row per declaration: the one of its highest version."""
    given = named.subquery()
    rank = func.row_number().over(
        partition_by=given.c.declaration_id, order_by=given.c.declaration_version.desc()
    )
    ranked = select(
        given.c.declaration_id, given.c.declaration_version, given.c.result, rank.label("rank")
    ).subquery()
    return (
        select(ranked.c.declaration_id, ranked.c.declaration_version, ranked.c.result)
        .where(ranked.c.rank == 1)
        .subquery()
    )


def _member(values: dict[str, Any]) -> ControlGroupMember:
    """The member, with its inspection only when it says something about the version drawn."""
    inspected, result = values["inspected_version"], values["result"]
    responded = (
        inspected is not None
        and result not in (None, NOT_PERFORMED)
        and inspected >= values["declaration_version"]
    )
    if not responded:
        values |= {"inspected_version": None, "result": None}
    return ControlGroupMember(**values)


def control_group(
    session: Session, as_of: datetime, inspected: InspectedVersions
) -> list[ControlGroupMember]:
    """One row per declaration in the control group as of ``as_of``, by declaration id, with
    the outcome ``inspected`` gives it.

    Only selected facts are read (a partial index covers them), and only members are returned.
    """
    facts = DecisionFact
    first = (
        select(facts.declaration_id, func.min(facts.declaration_version).label("version"))
        .where(facts.selected.is_(True), facts.decided_at <= as_of)
        .group_by(facts.declaration_id)
        .subquery()
    )
    statement = select(*_COLUMNS).join(
        first,
        (facts.declaration_id == first.c.declaration_id)
        & (facts.declaration_version == first.c.version),
    )
    named = inspected(as_of)
    if named is None:
        statement = statement.add_columns(
            literal(None).label("inspected_version"), literal(None).label("result")
        )
    else:
        latest = _latest(named)
        statement = statement.add_columns(
            latest.c.declaration_version.label("inspected_version"), latest.c.result
        ).outerjoin(latest, latest.c.declaration_id == facts.declaration_id)
    rows = session.execute(statement.order_by(facts.declaration_id)).all()
    return [_member(dict(row._mapping)) for row in rows]
