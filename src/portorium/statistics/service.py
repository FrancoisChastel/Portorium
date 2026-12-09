"""Statistics as of a time: the queries' rows through the pure functions.

Every function takes the deployment's ``Config`` (from ``config_of``), never a request's: the
weighting, the confidence level and the minimum are settings, so nobody can shop for the method
that makes a rule look good. A list is paged before its hits are read, and the control group is
weighed once per request.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from portorium.decisions.policy import PolicyDocument
from portorium.index.amendments import AmendedAfterControl, amended_after_control
from portorium.inspections.lists import policies
from portorium.rules.service import get_version
from portorium.settings import Settings
from portorium.statistics.figures import Config, Minimum, Shown, selectivity
from portorium.statistics.flags import (
    Flagged,
    Flags,
    rule_hits,
    rule_keys,
    threshold_hits,
    threshold_keys,
)
from portorium.statistics.inspected import first_reports
from portorium.statistics.observed import draw
from portorium.statistics.performance import (
    FlagPerformance,
    flag_performance,
    flagged_by,
    method_for,
)
from portorium.statistics.quality import Quality, quality
from portorium.statistics.queries import assemble, latest_reports, members
from portorium.statistics.summary import ControlGroupSummary, control_group_summary
from portorium.statistics.units import FlagKey

Hits = Callable[[Session, datetime, Mapping[FlagKey, Flagged], Mapping[int, PolicyDocument]], Flags]


@dataclass(frozen=True, slots=True)
class Measured:
    """One rule version or threshold, what it recommends, and its figures."""

    key: FlagKey
    title: str | None
    channel: str
    control_type: str
    selectivity: Shown | None
    performance: FlagPerformance


def config_of(settings: Settings) -> Config:
    return Config(
        weighting=settings.statistics_weighting,
        confidence=settings.statistics_confidence,
        minimum=Minimum(
            irregularities=settings.statistics_min_irregularities,
            inspections=settings.statistics_min_inspections,
        ),
    )


def sent_past(
    control_type: str, random_control_types: frozenset[str], known: Mapping[int, PolicyDocument]
) -> frozenset[str]:
    """The random control types weaker than ``control_type`` in the policies that give them:
    what a key recommending ``control_type`` flags is checked past them."""
    return frozenset(
        policy.random.control_type
        for policy in known.values()
        if policy.random.control_type in random_control_types
        and control_type in policy.control_types
        and policy.control_rank(control_type) > policy.control_rank(policy.random.control_type)
    )


def _count(counter: Counter[str], segment: str | None) -> int:
    return counter[segment] if segment is not None else sum(counter.values())


def _measure(
    session: Session,
    as_of: datetime,
    keys: Mapping[FlagKey, Flagged],
    hits: Hits,
    segment: str | None,
    config: Config,
) -> list[Measured]:
    """The figures of ``keys``: their hits, the control group weighed once, then each key."""
    known = policies(session)
    flags = hits(session, as_of, keys, known)
    rows = assemble(members(session, as_of, known), flags, latest_reports(session, as_of))
    drawn = draw(rows, segment, config)
    census = flagged_by(rows)
    measured = []
    for key, flagged in keys.items():
        method = method_for(flagged.channel, flagged.default_channels)
        past = sent_past(flagged.control_type, drawn.random_control_types, known)
        performance = flag_performance(
            census.get(key, []), drawn, key, method, flagged.evaluated_in, segment, config, past
        )
        shown = selectivity(
            _count(flagged.flagged, segment), _count(flagged.evaluated, segment), config.confidence
        )
        measured.append(
            Measured(key, flagged.title, flagged.channel, flagged.control_type, shown, performance)
        )
    return measured


def _page(keys: Mapping[FlagKey, Flagged], limit: int, offset: int) -> dict[FlagKey, Flagged]:
    chosen = sorted(keys)[offset : offset + limit]
    return {key: keys[key] for key in chosen}


def rule_performance(
    session: Session,
    as_of: datetime,
    config: Config,
    *,
    rule_id: str | None = None,
    segment: str | None = None,
    limit: int,
    offset: int,
) -> tuple[list[Measured], int]:
    """The rule versions evaluated by ``as_of`` (of ``rule_id`` when given), a page of them
    with their figures, and how many there are."""
    keys = rule_keys(session, as_of, rule_id)
    page = _page(keys, limit, offset)
    return _measure(session, as_of, page, rule_hits, segment, config), len(keys)


def rule_version_performance(
    session: Session,
    as_of: datetime,
    config: Config,
    rule_id: str,
    version: int,
    segment: str | None,
) -> Measured:
    """One rule version's figures; ``NotFound`` when it does not exist."""
    get_version(session, rule_id, version)
    keys = rule_keys(session, as_of, rule_id, version)
    (measured,) = _measure(session, as_of, keys, rule_hits, segment, config)
    return measured


def threshold_performance(
    session: Session,
    as_of: datetime,
    config: Config,
    *,
    signal: str | None = None,
    segment: str | None = None,
    limit: int,
    offset: int,
) -> tuple[list[Measured], int]:
    """The thresholds of the policies that decided something by ``as_of``, a page of them with
    their figures, and how many there are."""
    keys = threshold_keys(session, as_of, policies(session), signal)
    page = _page(keys, limit, offset)
    return _measure(session, as_of, page, threshold_hits, segment, config), len(keys)


def control_group_figures(
    session: Session, as_of: datetime, config: Config, segment: str | None
) -> ControlGroupSummary:
    """The control group's summary; with ``segment``, that segment's members only."""
    known = policies(session)
    drawn = members(session, as_of, known)
    if segment is not None:
        drawn = {key: member for key, member in drawn.items() if member.segment == segment}
    rows = assemble(drawn, {}, latest_reports(session, as_of))
    return control_group_summary(rows, config)


def random_quality(session: Session, start: datetime, end: datetime, config: Config) -> Quality:
    """The random-check monitor over the first reports signed from ``start`` to ``end``."""
    return quality(first_reports(session, start, end), config)


def amendments(
    session: Session, as_of: datetime, limit: int, offset: int
) -> tuple[list[AmendedAfterControl], int]:
    """The declarations amended after a control channel (P3), a page of them and how many."""
    found = amended_after_control(session, as_of)
    return found[offset : offset + limit], len(found)
