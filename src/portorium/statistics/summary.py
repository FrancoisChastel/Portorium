"""The control group's summary, per segment and overall.

For each segment: its members, the sampling rates they were drawn at, the response rate, and the
base rate within each control type performed, counting every irregularity and only material
irregularities. Overall, the same with each respondent weighted (``weights``). Only a random check
performed at its policy's random control type is a random reference: at any other control type
the base rate is ``NoRandomReference``. Each segment and the whole group carry an **alert**: what
its random references lack for the minimum, so an administration sees where its random checks are
too few to measure anything.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from portorium.statistics.figures import (
    WILSON,
    Config,
    Figure,
    Missing,
    NoRandomReference,
    Rate,
    missing,
)
from portorium.statistics.observed import (
    Observed,
    cell,
    control_types,
    draw,
    irregular,
    material_irregularity,
    observe,
    proportion,
)
from portorium.statistics.units import DeclarationRow

OVERALL = "overall"
CONTROL_GROUP = "control_group"


@dataclass(frozen=True, slots=True)
class BaseRates:
    control_type: str
    all: Figure
    material_irregularity: Figure


@dataclass(frozen=True, slots=True)
class GroupSummary:
    members: int
    response: Rate
    by_control_type: tuple[BaseRates, ...]
    missing: tuple[Missing, ...]
    """The alert: what the group's random references lack for the minimum."""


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


def _base_rates(
    observed: list[Observed], control_type: str, reference: bool, response: Rate, config: Config
) -> BaseRates:
    if not reference:
        nothing = NoRandomReference(WILSON)
        return BaseRates(control_type, nothing, nothing)
    random = [item for item in observed if item.control_type == control_type and item.reference]
    weighted = config.weighting == "inverse_rate"
    return BaseRates(
        control_type=control_type,
        all=proportion(random, irregular, CONTROL_GROUP, response, weighted, config),
        material_irregularity=proportion(
            random, material_irregularity, CONTROL_GROUP, response, weighted, config
        ),
    )


def _group(
    rows: Sequence[DeclarationRow],
    segment: str | None,
    config: Config,
    random_control_types: frozenset[str],
) -> tuple[GroupSummary, tuple[str, ...]]:
    drawn = draw(rows, segment, config, random_control_types)
    members = observe(drawn, None, None, config.confidence)
    by_type = tuple(
        _base_rates(
            members.observed,
            control_type,
            control_type in random_control_types,
            members.response,
            config,
        )
        for control_type in control_types(members.observed)
    )
    references = [item for item in members.observed if item.reference]
    alert = missing([cell(segment or OVERALL, references, irregular)], config.minimum)
    summary = GroupSummary(members.response.n, members.response, by_type, alert)
    return summary, drawn.unrepresented


def control_group_summary(
    rows: Sequence[DeclarationRow], config: Config, random_control_types: frozenset[str]
) -> ControlGroupSummary:
    """Every segment with a member, by segment, and the whole group."""
    rates: dict[str, set[float]] = {}
    for row in rows:
        if row.member is not None:
            rates.setdefault(row.member.segment, set()).add(row.member.rate)
    segments = tuple(
        SegmentSummary(
            segment,
            tuple(sorted(rates[segment])),
            _group(rows, segment, config, random_control_types)[0],
        )
        for segment in sorted(rates)
    )
    overall, left_out = _group(rows, None, config, random_control_types)
    return ControlGroupSummary(overall=overall, unrepresented=left_out, segments=segments)
