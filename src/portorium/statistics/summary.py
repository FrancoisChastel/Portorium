"""The control group's summary, per segment and overall.

For each segment: its members, the sampling rates they were drawn at, the response rate, and the
base rate within each control type performed, counting every irregularity and only material ones.
Overall, the same with each respondent weighted (``weights``). Each segment and the whole group
carry an **alert**: what is missing for the minimum, counted over every control type, so an
administration sees where its random checks are too few to measure anything.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from portorium.statistics.figures import Config, Figure, Missing, Rate, missing
from portorium.statistics.observed import (
    cell,
    control_types,
    drawn,
    irregular,
    material,
    proportion,
)
from portorium.statistics.units import DeclarationRow

OVERALL = "overall"
CONTROL_GROUP = "control_group"


@dataclass(frozen=True, slots=True)
class BaseRates:
    control_type: str
    all: Figure
    material: Figure


@dataclass(frozen=True, slots=True)
class GroupSummary:
    members: int
    response: Rate
    by_control_type: tuple[BaseRates, ...]
    missing: tuple[Missing, ...]
    """The alert: what the group lacks for the minimum, over every control type."""


@dataclass(frozen=True, slots=True)
class SegmentSummary:
    segment: str
    rates: tuple[float, ...]
    """The sampling rates its members were drawn at: one per policy rate in force."""
    group: GroupSummary


@dataclass(frozen=True, slots=True)
class ControlGroupSummary:
    overall: GroupSummary
    unrepresented: tuple[str, ...]
    segments: tuple[SegmentSummary, ...]


def _group(
    rows: Sequence[DeclarationRow], segment: str | None, config: Config
) -> tuple[GroupSummary, tuple[str, ...]]:
    members = drawn(rows, None, segment, config)
    weighted = config.weighting == "inverse_rate"
    response = members.response
    by_type = []
    for control_type in control_types(members.observed):
        within = [item for item in members.observed if item.control_type == control_type]
        by_type.append(
            BaseRates(
                control_type=control_type,
                all=proportion(within, irregular, CONTROL_GROUP, response, weighted, config),
                material=proportion(within, material, CONTROL_GROUP, response, weighted, config),
            )
        )
    alert = missing([cell(segment or OVERALL, members.observed, irregular)], config.minimum)
    return GroupSummary(response.n, response, tuple(by_type), alert), members.unrepresented


def control_group_summary(rows: Sequence[DeclarationRow], config: Config) -> ControlGroupSummary:
    """Every segment with a member, by segment, and the whole group."""
    rates: dict[str, set[float]] = {}
    for row in rows:
        if row.member is not None:
            rates.setdefault(row.member.segment, set()).add(row.member.rate)
    segments = tuple(
        SegmentSummary(segment, tuple(sorted(rates[segment])), _group(rows, segment, config)[0])
        for segment in sorted(rates)
    )
    overall, left_out = _group(rows, None, config)
    return ControlGroupSummary(overall=overall, unrepresented=left_out, segments=segments)
