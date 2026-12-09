"""Statistics as of a time: the queries' rows through the pure functions.

Every function takes the deployment's ``Config`` (from ``config_of``), never a request's: the
weighting, the confidence level and the minimum are settings, so nobody can shop for the method
that makes a rule look good.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from portorium.index.amendments import AmendedAfterControl, amended_after_control
from portorium.rules.service import get_version
from portorium.settings import Settings
from portorium.statistics.figures import Config, Minimum, Shown, selectivity
from portorium.statistics.flags import FlagFacts, Flagged, rule_flags, threshold_flags
from portorium.statistics.inspected import first_reports
from portorium.statistics.performance import FlagPerformance, flag_performance, method_for
from portorium.statistics.quality import Quality, quality
from portorium.statistics.queries import assemble, latest_reports, members
from portorium.statistics.summary import ControlGroupSummary, control_group_summary
from portorium.statistics.units import Flag, FlagKey, RuleKey, ThresholdKey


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


def _count(counter: Counter[str], segment: str | None) -> int:
    return counter[segment] if segment is not None else sum(counter.values())


def _measure(
    session: Session,
    as_of: datetime,
    facts: FlagFacts,
    keys: list[FlagKey],
    segment: str | None,
    config: Config,
) -> list[Measured]:
    wanted = set(keys)
    flags: dict[str, dict[FlagKey, Flag]] = {
        declaration_id: kept
        for declaration_id, found in facts.by_declaration.items()
        if (kept := {key: flag for key, flag in found.items() if key in wanted})
    }
    rows = assemble(members(session, as_of), flags, latest_reports(session, as_of))
    measured = []
    for key in keys:
        flagged: Flagged = facts.keys[key]
        method = method_for(flagged.channel, flagged.default_channels)
        measured.append(
            Measured(
                key=key,
                title=flagged.title,
                channel=flagged.channel,
                control_type=flagged.control_type,
                selectivity=selectivity(
                    _count(flagged.flagged, segment),
                    _count(flagged.evaluated, segment),
                    config.confidence,
                ),
                performance=flag_performance(rows, key, method, segment, config),
            )
        )
    return measured


def _page(keys: list[FlagKey], limit: int, offset: int) -> list[FlagKey]:
    return keys[offset : offset + limit]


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
    facts = rule_flags(session, as_of, rule_id)
    keys: list[FlagKey] = sorted(key for key in facts.keys if isinstance(key, RuleKey))
    return _measure(session, as_of, facts, _page(keys, limit, offset), segment, config), len(keys)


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
    facts = rule_flags(session, as_of, rule_id, version)
    (measured,) = _measure(session, as_of, facts, [RuleKey(rule_id, version)], segment, config)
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
    facts = threshold_flags(session, as_of, signal)
    keys: list[FlagKey] = sorted(key for key in facts.keys if isinstance(key, ThresholdKey))
    return _measure(session, as_of, facts, _page(keys, limit, offset), segment, config), len(keys)


def control_group_figures(
    session: Session, as_of: datetime, config: Config, segment: str | None
) -> ControlGroupSummary:
    """The control group's summary; with ``segment``, that segment's members only."""
    drawn = members(session, as_of)
    if segment is not None:
        drawn = {key: member for key, member in drawn.items() if member.segment == segment}
    rows = assemble(drawn, {}, latest_reports(session, as_of))
    return control_group_summary(rows, config)


def random_quality(
    session: Session, as_of: datetime, since: datetime | None, config: Config
) -> Quality:
    return quality(first_reports(session, as_of, since), config)


def amendments(
    session: Session, as_of: datetime, limit: int, offset: int
) -> tuple[list[AmendedAfterControl], int]:
    """The declarations amended after a control channel (P3), a page of them and how many."""
    found = amended_after_control(session, as_of)
    return found[offset : offset + limit], len(found)
