"""The figures of one rule version or signal threshold, within each control type performed.

Two ways of measuring lift (ADR 0007):

- **hybrid**, the default. Precision is a census: every declaration the rule flagged and whose
  latest report is of the version it flagged or a later one, with a result. It is divided by the
  control group's irregularity rate. Both are taken within the control type actually performed,
  since a documentary check finds less than a physical one. The interval is Miettinen and
  Nurminen's, the control group's counts being Kish's effective counts when weighted. The two
  groups share the random checks the rule flagged; that makes the interval wider than it needs
  to be, never narrower.
- **control_group**, for a rule that recommends the default channel, whose flagged declarations
  are not all inspected. Only random checks count: the flagged ones against all of them. Its
  interval is that of the ratio of flagged to unflagged random checks (two independent groups),
  mapped through ``lift = RR / (s RR + 1 - s)``, where ``s`` is the weighted share flagged.

Recall, the weighted share of irregular random checks the rule flagged, is always measured on
the control group. Every figure is computed twice: counting every irregularity, and counting only
material ones (an infraction of medium or high severity).

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from portorium.statistics.figures import (
    MIETTINEN_NURMINEN,
    MIETTINEN_NURMINEN_UNFLAGGED,
    WILSON,
    Config,
    Figure,
    NotEnough,
    Rate,
    Shown,
    missing,
    rate,
    share_count,
    shown_share,
)
from portorium.statistics.intervals import weighted_share
from portorium.statistics.observed import (
    Event,
    Observed,
    cell,
    control_types,
    drawn,
    effective,
    in_segment,
    irregular,
    material,
    observed_of,
    proportion,
    share,
)
from portorium.statistics.ratio import ratio_interval
from portorium.statistics.units import DeclarationRow, FlagKey

Method = Literal["hybrid", "control_group"]
CENSUS = "flagged"
CONTROL_GROUP = "control_group"
FLAGGED_CONTROL_GROUP = "flagged_control_group"
IRREGULAR_CONTROL_GROUP = "irregular_control_group"


@dataclass(frozen=True, slots=True)
class Figures:
    precision: Figure
    base_rate: Figure
    lift: Figure
    recall: Figure


@dataclass(frozen=True, slots=True)
class ControlTypeFigures:
    control_type: str
    all: Figures
    """Counting every irregularity."""
    material: Figures
    """Counting only material irregularities."""


@dataclass(frozen=True, slots=True)
class FlagPerformance:
    method: Method
    flagged: int
    """Declarations flagged at any version decided by ``as_of``."""
    census_response: Rate | None
    """Flagged declarations with a usable report, of all flagged; ``None`` for the
    control-group method, which has no census."""
    control_group_response: Rate
    unrepresented: tuple[str, ...]
    """Segments whose members never responded, left out of every weighted figure."""
    by_control_type: tuple[ControlTypeFigures, ...]


@dataclass(frozen=True, slots=True)
class _Context:
    method: Method
    census_response: Rate | None
    control_group_response: Rate
    config: Config

    @property
    def weighted(self) -> bool:
        return self.config.weighting == "inverse_rate"


def method_for(channel: str, default_channels: Iterable[str]) -> Method:
    """``control_group`` for a rule or threshold that recommends the default channel of a
    policy it flagged under: its flagged declarations are not all inspected."""
    return "control_group" if channel in set(default_channels) else "hybrid"


def _precision(
    census: list[Observed], members: list[Observed], event: Event, at: _Context
) -> Figure:
    if at.method == "hybrid":
        return proportion(census, event, CENSUS, at.census_response, False, at.config)
    flagged = [item for item in members if item.flagged]
    return proportion(
        flagged, event, FLAGGED_CONTROL_GROUP, at.control_group_response, at.weighted, at.config
    )


def _base_rate(members: list[Observed], event: Event, at: _Context) -> Figure:
    return proportion(
        members, event, CONTROL_GROUP, at.control_group_response, at.weighted, at.config
    )


def _hybrid_lift(
    census: list[Observed], members: list[Observed], event: Event, at: _Context
) -> Figure:
    cells = [cell(CENSUS, census, event), cell(CONTROL_GROUP, members, event)]
    short = missing(cells, at.config.minimum)
    if short:
        return NotEnough(MIETTINEN_NURMINEN, short)
    precision, base = share(census, event), share(members, event)
    interval = ratio_interval(
        precision.events, precision.n, *effective(base, at.weighted), at.config.confidence
    )
    counts = (
        share_count(CENSUS, precision, False, at.census_response),
        share_count(CONTROL_GROUP, base, at.weighted, at.control_group_response),
    )
    value = precision.value / base.value
    return Shown(value, interval.lower, interval.upper, MIETTINEN_NURMINEN, counts)


def _mapped(relative_risk: float, flagged_share: float) -> float:
    """The lift ``p_flagged / p_all`` for a ratio ``p_flagged / p_unflagged``."""
    if relative_risk == float("inf"):
        return 1.0 / flagged_share
    return relative_risk / (flagged_share * relative_risk + 1.0 - flagged_share)


def _control_group_lift(members: list[Observed], event: Event, at: _Context) -> Figure:
    flagged = [item for item in members if item.flagged]
    unflagged = [item for item in members if not item.flagged]
    cells = [cell(FLAGGED_CONTROL_GROUP, flagged, event), cell(CONTROL_GROUP, members, event)]
    short = missing(cells, at.config.minimum)
    if short:
        return NotEnough(MIETTINEN_NURMINEN_UNFLAGGED, short)
    flagged_rate, base = share(flagged, event), share(members, event)
    counts = (
        share_count(FLAGGED_CONTROL_GROUP, flagged_rate, at.weighted, at.control_group_response),
        share_count(CONTROL_GROUP, base, at.weighted, at.control_group_response),
    )
    if not unflagged:
        return Shown(1.0, 1.0, 1.0, MIETTINEN_NURMINEN_UNFLAGGED, counts)
    flagged_share = sum(item.weight for item in flagged) / sum(item.weight for item in members)
    relative = ratio_interval(
        *effective(flagged_rate, at.weighted),
        *effective(share(unflagged, event), at.weighted),
        at.config.confidence,
    )
    lower, upper = _mapped(relative.lower, flagged_share), _mapped(relative.upper, flagged_share)
    value = flagged_rate.value / base.value
    return Shown(value, lower, upper, MIETTINEN_NURMINEN_UNFLAGGED, counts)


def _recall(members: list[Observed], event: Event, at: _Context) -> Figure:
    short = missing([cell(CONTROL_GROUP, members, event)], at.config.minimum)
    if short:
        return NotEnough(WILSON, short)
    found = [item for item in members if event(item)]
    counted = weighted_share([(item.weight, item.flagged) for item in found])
    count = share_count(IRREGULAR_CONTROL_GROUP, counted, at.weighted, at.control_group_response)
    return shown_share(counted, count, at.config.confidence)


def _figures(
    census: list[Observed], members: list[Observed], event: Event, at: _Context
) -> Figures:
    hybrid = at.method == "hybrid"
    return Figures(
        precision=_precision(census, members, event, at),
        base_rate=_base_rate(members, event, at),
        lift=_hybrid_lift(census, members, event, at)
        if hybrid
        else _control_group_lift(members, event, at),
        recall=_recall(members, event, at),
    )


def flag_performance(
    rows: Sequence[DeclarationRow],
    key: FlagKey,
    method: Method,
    segment: str | None,
    config: Config,
) -> FlagPerformance:
    """The figures of the rule version or threshold ``key``, within ``segment`` when given: the
    census of what it flagged there, and the members drawn there."""
    members = drawn(rows, key, segment, config)
    flagged_rows = [
        row for row in rows if key in row.flags and in_segment(segment, row.flags[key].segment)
    ]
    census: list[Observed] = []
    census_response = None
    if method == "hybrid":
        reports = [row.census_report(key) for row in flagged_rows]
        census = [observed_of(report, 1.0, True) for report in reports if report is not None]
        census_response = rate(len(census), len(flagged_rows), config.confidence)
    at = _Context(method, census_response, members.response, config)
    by_type = []
    for control_type in control_types(census, members.observed):
        within = [item for item in census if item.control_type == control_type]
        random = [item for item in members.observed if item.control_type == control_type]
        by_type.append(
            ControlTypeFigures(
                control_type=control_type,
                all=_figures(within, random, irregular, at),
                material=_figures(within, random, material, at),
            )
        )
    return FlagPerformance(
        method=method,
        flagged=len(flagged_rows),
        census_response=census_response,
        control_group_response=members.response,
        unrepresented=members.unrepresented,
        by_control_type=tuple(by_type),
    )
