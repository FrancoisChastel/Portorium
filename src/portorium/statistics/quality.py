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

**Never per officer, and never by subtraction.** The network figure needs at least
``MIN_OFFICERS`` officers, and so does each office shown. The offices not shown are folded into
the network figure; when the folded offices together have fewer than ``MIN_OFFICERS`` officers,
the network minus the shown offices would give them away, so shown offices are folded too, the
smallest first, until the folded ones reach the threshold.

Pure: values in, values out.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from portorium.statistics.figures import NEWCOMBE, WELCH, Cell, Config, Minimum, Missing, missing
from portorium.statistics.intervals import Difference, newcombe_difference, wilson
from portorium.statistics.means import Sample, summarise, t_quantile, welch_difference

MIN_OFFICERS = 5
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


@dataclass(frozen=True, slots=True)
class ControlQuality:
    control_type: str
    random: int
    targeted: int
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


def _control(inspected: Sequence[Inspected], control_type: str, config: Config) -> ControlQuality:
    within = [item for item in inspected if item.control_type == control_type]
    random = [item for item in within if item.kind == RANDOM]
    targeted = [item for item in within if item.kind == TARGETED]

    def means(of: Callable[[Inspected], float | None]) -> Comparison:
        return _means(_values(random, of), _values(targeted, of), config)

    def shares(of: Callable[[Inspected], bool]) -> Comparison:
        return _shares([of(item) for item in random], [of(item) for item in targeted], config)

    return ControlQuality(
        control_type=control_type,
        random=len(random),
        targeted=len(targeted),
        waiting_seconds=means(lambda item: item.waiting_seconds),
        active_seconds=means(lambda item: item.active_seconds),
        complete=shares(lambda item: item.complete),
        checklist_coverage=means(lambda item: item.checklist_share),
        outcome_captured=shares(lambda item: item.captured),
        direct_openings=shares(lambda item: item.direct),
    )


def _group(inspected: Sequence[Inspected], config: Config) -> QualityGroup:
    control_types = sorted({item.control_type for item in inspected})
    return QualityGroup(
        officers=len({item.officer for item in inspected}),
        by_control_type=tuple(_control(inspected, kind, config) for kind in control_types),
    )


def _shown_offices(inspected: Sequence[Inspected]) -> list[str]:
    """The offices with enough officers, less those that would give the folded ones away."""
    officers: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    for item in inspected:
        officers.setdefault(item.office, set()).add(item.officer)
        counts[item.office] = counts.get(item.office, 0) + 1
    shown = [office for office, names in officers.items() if len(names) >= MIN_OFFICERS]
    folded = [office for office in officers if office not in shown]

    def folded_officers() -> int:
        return len(set().union(*(officers[office] for office in folded)))

    while folded and shown and folded_officers() < MIN_OFFICERS:
        smallest = min(shown, key=lambda office: (len(officers[office]), counts[office], office))
        shown.remove(smallest)
        folded.append(smallest)
    return sorted(shown)


def quality(inspected: Sequence[Inspected], config: Config) -> Quality:
    """The network figures, and those of each office that can be shown, by office."""
    everyone = len({item.officer for item in inspected})
    if everyone < MIN_OFFICERS:
        folded = tuple(sorted({item.office for item in inspected}))
        return Quality(officers=everyone, network=None, offices=(), folded=folded)
    shown = _shown_offices(inspected)
    offices = tuple(
        OfficeQuality(office, _group([item for item in inspected if item.office == office], config))
        for office in shown
    )
    folded = tuple(sorted({item.office for item in inspected} - set(shown)))
    return Quality(everyone, _group(inspected, config), offices, folded)
