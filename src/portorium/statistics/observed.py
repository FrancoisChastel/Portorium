"""Inspections as figures count them, and the random checks with their weights.

An ``Observed`` is one inspection with a usable result: its control type performed, its weight,
whether it found an irregularity, whether a material one, and whether the rule or threshold being
measured flagged it. ``drawn`` turns the control group's rows into weighted observations, with the
group's response rate and the segments that could not be weighted.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from portorium.statistics.figures import (
    WILSON,
    Cell,
    Config,
    Figure,
    NotEnough,
    Rate,
    missing,
    rate,
    share_count,
    shown_share,
)
from portorium.statistics.intervals import Share, weighted_share
from portorium.statistics.units import DeclarationRow, FlagKey, Report
from portorium.statistics.weights import segment_responses, unrepresented, weight


@dataclass(frozen=True, slots=True)
class Observed:
    control_type: str
    weight: float
    irregular: bool
    material: bool
    flagged: bool


Event = Callable[[Observed], bool]


@dataclass(frozen=True, slots=True)
class Drawn:
    """The control group's members that responded, weighted, and what the weights rest on."""

    observed: list[Observed]
    response: Rate
    unrepresented: tuple[str, ...]


def irregular(observed: Observed) -> bool:
    return observed.irregular


def material(observed: Observed) -> bool:
    return observed.material


def cell(name: str, observed: Sequence[Observed], event: Event) -> Cell:
    return Cell(name, len(observed), sum(1 for item in observed if event(item)))


def share(observed: Sequence[Observed], event: Event) -> Share:
    return weighted_share([(item.weight, event(item)) for item in observed])


def effective(counted: Share, weighted: bool) -> tuple[float, float]:
    """A share's events and n, Kish's effective ones when weighted, for a ratio interval."""
    n = counted.effective_n if weighted else float(counted.n)
    return counted.value * n, n


def proportion(
    observed: Sequence[Observed],
    event: Event,
    name: str,
    response: Rate | None,
    weighted: bool,
    config: Config,
) -> Figure:
    """The (weighted) share of ``observed`` that are events, if its cell meets the minimum."""
    short = missing([cell(name, observed, event)], config.minimum)
    if short:
        return NotEnough(WILSON, short)
    counted = share(observed, event)
    count = share_count(name, counted, weighted, response)
    return shown_share(counted, count, config.confidence)


def observed_of(report: Report, weight_of: float, flagged: bool) -> Observed:
    return Observed(
        control_type=report.control_performed,
        weight=weight_of,
        irregular=report.irregular,
        material=report.material,
        flagged=flagged,
    )


def in_segment(segment: str | None, of: str) -> bool:
    return segment is None or segment == of


def drawn(
    rows: Sequence[DeclarationRow], key: FlagKey | None, segment: str | None, config: Config
) -> Drawn:
    """The members drawn in ``segment`` (every segment when ``None``) that responded, each with
    its weight and whether ``key`` flagged it."""
    members = [
        row for row in rows if row.member is not None and in_segment(segment, row.member.segment)
    ]
    responses = segment_responses(row.member for row in members if row.member is not None)
    observed = []
    for row in members:
        report = row.member_report()
        if report is not None and row.member is not None:
            weight_of = weight(row.member, responses, config.weighting)
            observed.append(observed_of(report, weight_of, key is not None and key in row.flags))
    response = rate(len(observed), len(members), config.confidence)
    return Drawn(observed, response, unrepresented(responses))


def control_types(*groups: Sequence[Observed]) -> list[str]:
    """Every control type performed in ``groups``, in alphabetical order."""
    return sorted({item.control_type for group in groups for item in group})
