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
  ``as_of``: the latest revision of its signed report (``reports.latest``). A member without one
  is non-response, not clean. A report on a declaration that was never selected adds nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, func, literal, select
from sqlalchemy.orm import Session

from portorium.index.orm import DecisionFact
from portorium.reports.latest import inspected_versions

InspectedVersions = Callable[[datetime], Select[str, int] | None]
"""Given ``as_of``, a query of ``(declaration_id, declaration_version)`` naming, for each
declaration inspected by ``as_of``, the version of its latest inspection, or ``None`` when nothing
is recorded. An inspection is of a declaration, and its version is the latest version of the
declaration decided when the inspection opened (``inspections.declaration_version``). The columns
must carry those two names. It must return at most one row per declaration; should it return
more, the highest version is kept. Signed reports give it (``reports.latest.inspected_versions``).
"""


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


def control_group(
    session: Session, as_of: datetime, inspected: InspectedVersions = inspected_versions
) -> list[ControlGroupMember]:
    """One row per declaration in the control group as of ``as_of``, by declaration id.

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
        statement = statement.add_columns(literal(None).label("inspected_version"))
    else:
        given = named.subquery()
        latest = (
            select(given.c.declaration_id, func.max(given.c.declaration_version).label("version"))
            .group_by(given.c.declaration_id)
            .subquery()
        )
        statement = statement.add_columns(latest.c.version.label("inspected_version")).outerjoin(
            latest, latest.c.declaration_id == facts.declaration_id
        )
    rows = session.execute(statement.order_by(facts.declaration_id)).all()
    return [ControlGroupMember(**row._mapping) for row in rows]
