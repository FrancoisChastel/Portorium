"""How random checks are inspected, compared with targeted inspections (ADR 0013).

If officers inspect random checks more lightly, fewer problems are found in them and every rule
looks better than it is. Each declaration's first report is compared, random checks (members of
the control group whose first selected version is the one inspected or an earlier one) against
the others, on:

- the time waited from the first version with a control outcome to the opening, and the active
  time: means, compared with Welch's interval;
- completeness (no checklist item left unticked and no finding field left for the risk office),
  outcome capture (a result other than ``not_performed`` or ``inconclusive``) and the share of
  direct openings (not "start next"): shares, compared with Newcombe's interval;
- checklist coverage: the mean share of the checklist ticked, over reports with a checklist.

Each difference is random minus targeted. A group needs the minimum number of inspections for its
comparison to be shown. Figures are for the network and for each office with at least
``MIN_OFFICERS`` officers in the period, never for an officer; smaller offices count only in the
network figure.

Pure: values in, values out.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from portorium.statistics.figures import (
    NEWCOMBE,
    WELCH,
    Cell,
    Config,
    Minimum,
    Missing,
    missing,
)
from portorium.statistics.intervals import Difference, newcombe_difference, wilson
from portorium.statistics.means import Sample, summarise, t_quantile, welch_difference

MIN_OFFICERS = 5
RANDOM = "random"
TARGETED = "targeted"


@dataclass(frozen=True, slots=True)
class Inspected:
    """A declaration's first report, as the monitor reads it."""

    office: str
    officer: str
    random: bool
    waiting_seconds: float | None
    """``None`` when no version had a control outcome before the opening."""
    active_seconds: float
    complete: bool
    checklist_share: float | None
    """``None`` for a control type without a checklist."""
    captured: bool
    direct: bool


@dataclass(frozen=True, slots=True)
class GroupValue:
    value: float
    lower: float
    upper: float
    n: int


@dataclass(frozen=True, slots=True)
class Comparison:
    """Random against targeted; all ``None`` with what is missing when a group is too small."""

    method: str
    random: GroupValue | None
    targeted: GroupValue | None
    difference: Difference | None
    missing: tuple[Missing, ...]


@dataclass(frozen=True, slots=True)
class QualityFigures:
    random: int
    targeted: int
    waiting_seconds: Comparison
    active_seconds: Comparison
    complete: Comparison
    checklist_coverage: Comparison
    outcome_captured: Comparison
    direct_openings: Comparison


@dataclass(frozen=True, slots=True)
class OfficeQuality:
    office: str
    officers: int
    figures: QualityFigures


@dataclass(frozen=True, slots=True)
class Quality:
    network: QualityFigures
    offices: tuple[OfficeQuality, ...]
    folded: tuple[str, ...]
    """Offices with fewer than ``MIN_OFFICERS`` officers: counted in the network figure only."""


def _short(random: int, targeted: int, config: Config) -> tuple[Missing, ...]:
    needed = Minimum(irregularities=0, inspections=max(2, config.minimum.inspections))
    return missing([Cell(RANDOM, random, 0), Cell(TARGETED, targeted, 0)], needed)


def _shares(random: list[bool], targeted: list[bool], config: Config) -> Comparison:
    short = _short(len(random), len(targeted), config)
    if short:
        return Comparison(NEWCOMBE, None, None, None, short)

    def group(values: list[bool]) -> GroupValue:
        interval = wilson(sum(values), len(values), config.confidence)
        return GroupValue(sum(values) / len(values), interval.lower, interval.upper, len(values))

    difference = newcombe_difference(
        sum(random), len(random), sum(targeted), len(targeted), config.confidence
    )
    return Comparison(NEWCOMBE, group(random), group(targeted), difference, ())


def _mean(sample: Sample, confidence: float) -> GroupValue:
    half = t_quantile(0.5 + confidence / 2, sample.n - 1) * math.sqrt(sample.variance / sample.n)
    return GroupValue(sample.mean, sample.mean - half, sample.mean + half, sample.n)


def _means(random: list[float], targeted: list[float], config: Config) -> Comparison:
    short = _short(len(random), len(targeted), config)
    if short:
        return Comparison(WELCH, None, None, None, short)
    first, second = summarise(random), summarise(targeted)
    difference = welch_difference(first, second, config.confidence)
    return Comparison(
        WELCH, _mean(first, config.confidence), _mean(second, config.confidence), difference, ()
    )


def _values(group: Sequence[Inspected], of: Callable[[Inspected], float | None]) -> list[float]:
    return [value for item in group if (value := of(item)) is not None]


def _figures(inspected: Sequence[Inspected], config: Config) -> QualityFigures:
    random = [item for item in inspected if item.random]
    targeted = [item for item in inspected if not item.random]

    def means(of: Callable[[Inspected], float | None]) -> Comparison:
        return _means(_values(random, of), _values(targeted, of), config)

    def shares(of: Callable[[Inspected], bool]) -> Comparison:
        return _shares([of(item) for item in random], [of(item) for item in targeted], config)

    return QualityFigures(
        random=len(random),
        targeted=len(targeted),
        waiting_seconds=means(lambda item: item.waiting_seconds),
        active_seconds=means(lambda item: item.active_seconds),
        complete=shares(lambda item: item.complete),
        checklist_coverage=means(lambda item: item.checklist_share),
        outcome_captured=shares(lambda item: item.captured),
        direct_openings=shares(lambda item: item.direct),
    )


def quality(inspected: Sequence[Inspected], config: Config) -> Quality:
    """The network figures, and those of each office with enough officers, by office."""
    officers: dict[str, set[str]] = {}
    for item in inspected:
        officers.setdefault(item.office, set()).add(item.officer)
    shown = sorted(office for office, names in officers.items() if len(names) >= MIN_OFFICERS)
    offices = tuple(
        OfficeQuality(
            office=office,
            officers=len(officers[office]),
            figures=_figures([item for item in inspected if item.office == office], config),
        )
        for office in shown
    )
    folded = tuple(sorted(office for office in officers if office not in shown))
    return Quality(network=_figures(inspected, config), offices=offices, folded=folded)
