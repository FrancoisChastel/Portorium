"""The unit of the random control group: each declaration counted once.

The draw is ``HMAC-SHA256(seed, declaration_id)``, so every version of a declaration gets the
same draw value under the same seed. A version is selected when that draw is below the rate of
*its* segment under the policy version it was decided with. An amendment that changes a field the
policy segments by (office, flow, regime, HS chapter), or a policy that changes the rate, can
therefore select a version whose earlier version was not selected, or the other way round. A new
seed (``seed_id``) gives a new draw.

So the control group takes one version per declaration, the unit version:

* the version that was inspected, when one was (inspections arrive in 0.2's P2);
* otherwise the highest version decided as of ``as_of``.

A declaration belongs to the control group when its unit version was selected. Its segment and
rate are that version's.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, Subquery, func, select
from sqlalchemy.orm import Session

from portorium.index.orm import DecisionFact

InspectedVersions = Callable[[datetime], Select[str, int] | None]
"""The seam for P2. Given ``as_of``, a query of ``(declaration_id, declaration_version)``, one row
per declaration, naming the version inspected as of ``as_of``; or ``None`` when nothing records
inspections. The columns must carry those two names."""


def no_inspections(as_of: datetime) -> None:
    """Until inspections are recorded, no declaration has an inspected version."""
    return None


@dataclass(frozen=True, slots=True)
class ControlGroupMember:
    declaration_id: str
    declaration_version: int
    decision_id: str
    decided_at: datetime
    policy_version: int
    segment: str
    rate: float
    channel: str
    control_type: str


def _unit_versions(as_of: datetime, inspected: InspectedVersions) -> Subquery:
    latest = (
        select(
            DecisionFact.declaration_id,
            func.max(DecisionFact.declaration_version).label("version"),
        )
        .where(DecisionFact.decided_at <= as_of)
        .group_by(DecisionFact.declaration_id)
    )
    chosen = inspected(as_of)
    if chosen is None:
        return latest.subquery()
    decided, picked = latest.subquery(), chosen.subquery()
    return (
        select(
            decided.c.declaration_id,
            func.coalesce(picked.c.declaration_version, decided.c.version).label("version"),
        )
        .select_from(decided)
        .outerjoin(picked, picked.c.declaration_id == decided.c.declaration_id)
        .subquery()
    )


def control_group(
    session: Session, as_of: datetime, inspected: InspectedVersions = no_inspections
) -> list[ControlGroupMember]:
    """One row per declaration in the control group as of ``as_of``, by declaration id."""
    units = _unit_versions(as_of, inspected)
    facts = session.execute(
        select(DecisionFact)
        .join(
            units,
            (DecisionFact.declaration_id == units.c.declaration_id)
            & (DecisionFact.declaration_version == units.c.version),
        )
        .where(DecisionFact.selected.is_(True), DecisionFact.decided_at <= as_of)
        .order_by(DecisionFact.declaration_id)
    ).scalars()
    return [
        ControlGroupMember(
            declaration_id=fact.declaration_id,
            declaration_version=fact.declaration_version,
            decision_id=fact.decision_id,
            decided_at=fact.decided_at,
            policy_version=fact.policy_version,
            segment=fact.segment,
            rate=fact.rate,
            channel=fact.channel,
            control_type=fact.control_type,
        )
        for fact in facts
    ]
