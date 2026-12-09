"""How random checks are inspected, compared with targeted inspections (ADR 0013).

If officers inspect random checks more lightly, fewer problems are found in them and every rule
looks better than it is. Each declaration's first report is compared, **random** checks (the
controlling decision was selected and nothing else called for a control: the officer saw no
reason) against **targeted** ones (the controlling decision carried reasons; a random check with
reasons is targeted), within each control type performed, on:

- the time waited from the first version with a control outcome to the opening, and the active
  time: means, compared with Welch's interval;
- completeness (no checklist item left unticked and no finding field left for the risk office),
  outcome capture (a result other than ``not_performed`` or ``inconclusive``) and the share of
  direct openings (not "start next"): shares, compared with Newcombe's interval;
- checklist coverage: the mean share of the checklist ticked, over reports with a checklist.

Each difference is random minus targeted. A group needs the minimum number of inspections for its
comparison to be shown.

**Never per officer, and never by subtraction.** Each figure is of one cell (the network or an
office, a control type, a kind, and the reports that carry its measure) and is shown only if the
reports it counts were signed by at least ``MIN_OFFICERS`` officers, and only if the cells withheld
beside it cannot be worked out from the network row (``disclosure``). A comparison with a kind
withheld is withheld whole.

Pure: values in, values out.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from portorium.statistics.disclosure import (
    MIN_OFFICERS,
    NETWORK,
    CellKey,
    shown_cells,
    shown_offices,
)
from portorium.statistics.figures import NEWCOMBE, WELCH, Cell, Config, Minimum, Missing, missing
from portorium.statistics.intervals import Difference, newcombe_difference, wilson
from portorium.statistics.means import Sample, summarise, t_quantile, welch_difference

Kind = Literal["random", "targeted"]
RANDOM: Kind = "random"
TARGETED: Kind = "targeted"


@dataclass(frozen=True, slots=True)
class Inspected:
    """A declaration's first report, as the monitor reads it."""

    office: str
    officer: str
    kind: Kind
    control_type: str
    """The control performed."""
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
    withheld: tuple[str, ...] = ()
    """The kinds whose cell has too few officers to be shown: the comparison is withheld."""


@dataclass(frozen=True, slots=True)
class ControlQuality:
    control_type: str
    random: int | None
    """Random checks; ``None`` when their cell is withheld."""
    targeted: int | None
    waiting_seconds: Comparison
    active_seconds: Comparison
    complete: Comparison
    checklist_coverage: Comparison
    outcome_captured: Comparison
    direct_openings: Comparison


@dataclass(frozen=True, slots=True)
class QualityGroup:
    officers: int
    by_control_type: tuple[ControlQuality, ...]


@dataclass(frozen=True, slots=True)
class OfficeQuality:
    office: str
    figures: QualityGroup


@dataclass(frozen=True, slots=True)
class Quality:
    officers: int
    """Distinct officers in the period."""
    network: QualityGroup | None
    """``None`` below ``MIN_OFFICERS`` officers."""
    offices: tuple[OfficeQuality, ...]
    folded: tuple[str, ...]
    """Offices counted in the network figure only."""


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
    confidence = config.confidence
    return Comparison(WELCH, _mean(first, confidence), _mean(second, confidence), difference, ())


def _values(group: Sequence[Inspected], of: Callable[[Inspected], float | None]) -> list[float]:
    return [value for item in group if (value := of(item)) is not None]


EVERY_REPORT = "inspections"
WAITING = "waiting_seconds"
CHECKLIST = "checklist_coverage"
MEASURES: dict[str, Callable[[Inspected], bool]] = {
    EVERY_REPORT: lambda item: True,
    WAITING: lambda item: item.waiting_seconds is not None,
    CHECKLIST: lambda item: item.checklist_share is not None,
}
"""Which reports each figure counts: most count every report, the waiting time and the checklist
coverage only those that carry one. The officer minimum applies to the reports counted."""
Allowed = Callable[[Kind, str], bool]


def _control(
    inspected: Sequence[Inspected], control_type: str, config: Config, allowed: Allowed
) -> ControlQuality:
    within = [item for item in inspected if item.control_type == control_type]
    random = [item for item in within if item.kind == RANDOM]
    targeted = [item for item in within if item.kind == TARGETED]

    def withheld(measure: str) -> tuple[str, ...]:
        return tuple(kind for kind in (RANDOM, TARGETED) if not allowed(kind, measure))

    def means(of: Callable[[Inspected], float | None], measure: str) -> Comparison:
        if hidden := withheld(measure):
            return Comparison(WELCH, None, None, None, (), hidden)
        return _means(_values(random, of), _values(targeted, of), config)

    def shares(of: Callable[[Inspected], bool]) -> Comparison:
        if hidden := withheld(EVERY_REPORT):
            return Comparison(NEWCOMBE, None, None, None, (), hidden)
        return _shares([of(item) for item in random], [of(item) for item in targeted], config)

    return ControlQuality(
        control_type=control_type,
        random=len(random) if allowed(RANDOM, EVERY_REPORT) else None,
        targeted=len(targeted) if allowed(TARGETED, EVERY_REPORT) else None,
        waiting_seconds=means(lambda item: item.waiting_seconds, WAITING),
        active_seconds=means(lambda item: item.active_seconds, EVERY_REPORT),
        complete=shares(lambda item: item.complete),
        checklist_coverage=means(lambda item: item.checklist_share, CHECKLIST),
        outcome_captured=shares(lambda item: item.captured),
        direct_openings=shares(lambda item: item.direct),
    )


def _allowed(
    inspected: Sequence[Inspected], control_type: str, cells: frozenset[CellKey], office: str | None
) -> Allowed:
    """Whether a kind's figure for a measure may be shown: its cell can be shown, or no report of
    that kind carries the measure."""
    within = [item for item in inspected if item.control_type == control_type]

    def allowed(kind: Kind, measure: str) -> bool:
        carries = MEASURES[measure]
        present = any(item.kind == kind and carries(item) for item in within)
        return not present or (office, control_type, kind, measure) in cells

    return allowed


def _group(
    inspected: Sequence[Inspected], config: Config, cells: frozenset[CellKey], office: str | None
) -> QualityGroup:
    control_types = sorted({item.control_type for item in inspected})
    return QualityGroup(
        officers=len({item.officer for item in inspected}),
        by_control_type=tuple(
            _control(
                inspected, control_type, config, _allowed(inspected, control_type, cells, office)
            )
            for control_type in control_types
        ),
    )


def quality(inspected: Sequence[Inspected], config: Config) -> Quality:
    """The network figures, and those of each office that can be shown, by office."""
    everyone = len({item.officer for item in inspected})
    if everyone < MIN_OFFICERS:
        folded = tuple(sorted({item.office for item in inspected}))
        return Quality(officers=everyone, network=None, offices=(), folded=folded)
    shown = shown_offices(inspected)
    cells = shown_cells(inspected, shown, MEASURES)
    offices = tuple(
        OfficeQuality(
            office,
            _group([item for item in inspected if item.office == office], config, cells, office),
        )
        for office in shown
    )
    folded = tuple(sorted({item.office for item in inspected} - set(shown)))
    return Quality(everyone, _group(inspected, config, cells, NETWORK), offices, folded)


__all__ = ["MIN_OFFICERS", "Comparison", "ControlQuality", "Inspected", "Quality", "quality"]
