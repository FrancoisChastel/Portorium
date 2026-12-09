"""What the statistics routes return.

Every figure is ``FigureOut``: shown with its value, interval, method and the counts it rests on
(each with its response rate), or ``not_enough_inspections`` with what each cell is missing and
no value. Every response states its ``as_of``, its confidence level and the settings it was
computed with.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from portorium.statistics.figures import Config, Count, Figure, Missing, NotEnough, Rate, Shown
from portorium.statistics.intervals import Difference
from portorium.statistics.performance import ControlTypeFigures, Figures, FlagPerformance
from portorium.statistics.quality import Comparison, ControlQuality, GroupValue, QualityGroup

NOT_ENOUGH = "not_enough_inspections"
NO_RANDOM_REFERENCE = "no_random_reference"
Status = Literal["shown", "not_enough_inspections", "no_random_reference"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class SettingsOut(Frozen):
    weighting: Literal["inverse_rate", "unweighted"]
    confidence: float
    min_irregularities: int
    min_inspections: int


class Basis(Frozen):
    """What every statistics response was computed with."""

    as_of: datetime
    confidence: float
    settings: SettingsOut


class RateOut(Frozen):
    events: int
    n: int
    value: float | None
    lower: float | None
    upper: float | None
    method: Literal["wilson"] = "wilson"


class CountOut(Frozen):
    name: str
    events: int
    n: int
    effective_n: float | None
    response: RateOut | None
    inconclusive: RateOut | None
    """Inconclusive reports in the cell, of all its performed ones: non-response."""


class MissingOut(Frozen):
    cell: str
    irregularities: int
    inspections: int


class FigureOut(Frozen):
    status: Status
    method: str
    value: float | None
    lower: float | None
    upper: float | None
    counts: list[CountOut]
    missing: list[MissingOut]


class FiguresOut(Frozen):
    precision: FigureOut
    base_rate: FigureOut
    lift: FigureOut
    recall: FigureOut


class ControlTypeOut(Frozen):
    control_type: str
    all: FiguresOut
    material_irregularity: FiguresOut


class PerformanceOut(Frozen):
    method: Literal["hybrid", "control_group"]
    channel: str
    control_type: str
    flagged: int
    selectivity: FigureOut | None
    census_response: RateOut | None
    control_group_response: RateOut
    unrepresented: list[str]
    by_control_type: list[ControlTypeOut]


class _Rule(Frozen):
    rule_id: str
    version: int
    title: str | None


class _Threshold(Frozen):
    signal: str
    at_least: float


class RulePerformanceOut(PerformanceOut, _Rule):
    """A rule version: what it is, then its figures."""


class ThresholdPerformanceOut(PerformanceOut, _Threshold):
    """A threshold: its signal and score, then its figures."""


def basis(as_of: datetime, config: Config) -> Basis:
    settings = SettingsOut(
        weighting=config.weighting,
        confidence=config.confidence,
        min_irregularities=config.minimum.irregularities,
        min_inspections=config.minimum.inspections,
    )
    return Basis(as_of=as_of, confidence=config.confidence, settings=settings)


def rate_out(rate: Rate) -> RateOut:
    return RateOut(
        events=rate.events, n=rate.n, value=rate.value, lower=rate.lower, upper=rate.upper
    )


def _count(count: Count) -> CountOut:
    response = None if count.response is None else rate_out(count.response)
    return CountOut(
        name=count.name,
        events=count.events,
        n=count.n,
        effective_n=count.effective_n,
        response=response,
        inconclusive=None if count.inconclusive is None else rate_out(count.inconclusive),
    )


def missing_out(missing: tuple[Missing, ...]) -> list[MissingOut]:
    return [
        MissingOut(cell=item.cell, irregularities=item.irregularities, inspections=item.inspections)
        for item in missing
    ]


def figure_out(figure: Figure) -> FigureOut:
    if isinstance(figure, Shown):
        return FigureOut(
            status="shown",
            method=figure.method,
            value=figure.value,
            lower=figure.lower,
            upper=figure.upper,
            counts=[_count(count) for count in figure.counts],
            missing=[],
        )
    return FigureOut(
        status=NOT_ENOUGH if isinstance(figure, NotEnough) else NO_RANDOM_REFERENCE,
        method=figure.method,
        value=None,
        lower=None,
        upper=None,
        counts=[],
        missing=missing_out(figure.missing) if isinstance(figure, NotEnough) else [],
    )


def _figures(figures: Figures) -> FiguresOut:
    return FiguresOut(
        precision=figure_out(figures.precision),
        base_rate=figure_out(figures.base_rate),
        lift=figure_out(figures.lift),
        recall=figure_out(figures.recall),
    )


def _by_type(item: ControlTypeFigures) -> ControlTypeOut:
    return ControlTypeOut(
        control_type=item.control_type,
        all=_figures(item.all),
        material_irregularity=_figures(item.material_irregularity),
    )


def performance_fields(
    performance: FlagPerformance, channel: str, control_type: str, selectivity: Shown | None
) -> dict[str, object]:
    census = performance.census_response
    return {
        "method": performance.method,
        "channel": channel,
        "control_type": control_type,
        "flagged": performance.flagged,
        "selectivity": None if selectivity is None else figure_out(selectivity),
        "census_response": None if census is None else rate_out(census),
        "control_group_response": rate_out(performance.control_group_response),
        "unrepresented": list(performance.unrepresented),
        "by_control_type": [_by_type(item) for item in performance.by_control_type],
    }


class GroupValueOut(Frozen):
    value: float
    lower: float
    upper: float
    n: int


class DifferenceOut(Frozen):
    """Random minus targeted."""

    value: float
    lower: float
    upper: float


class ComparisonOut(Frozen):
    status: Literal["shown", "not_enough_inspections", "too_few_officers"]
    method: str
    random: GroupValueOut | None
    targeted: GroupValueOut | None
    difference: DifferenceOut | None
    missing: list[MissingOut]
    withheld: list[str]
    """The kinds whose cell has fewer officers than the minimum: the comparison is withheld."""


class ControlQualityOut(Frozen):
    control_type: str
    random_inspections: int | None
    """``null`` when the cell of random checks has too few officers to be shown."""
    targeted_inspections: int | None
    waiting_seconds: ComparisonOut
    active_seconds: ComparisonOut
    complete: ComparisonOut
    checklist_coverage: ComparisonOut
    outcome_captured: ComparisonOut
    direct_openings: ComparisonOut


class QualityGroupOut(Frozen):
    officers: int
    by_control_type: list[ControlQualityOut]


def _group(value: GroupValue | None) -> GroupValueOut | None:
    if value is None:
        return None
    return GroupValueOut(value=value.value, lower=value.lower, upper=value.upper, n=value.n)


def _difference(difference: Difference | None) -> DifferenceOut | None:
    if difference is None:
        return None
    return DifferenceOut(value=difference.value, lower=difference.lower, upper=difference.upper)


def _comparison(comparison: Comparison) -> ComparisonOut:
    status: Literal["shown", "not_enough_inspections", "too_few_officers"] = (
        "too_few_officers"
        if comparison.withheld
        else "shown"
        if comparison.difference is not None
        else "not_enough_inspections"
    )
    return ComparisonOut(
        status=status,
        method=comparison.method,
        random=_group(comparison.random),
        targeted=_group(comparison.targeted),
        difference=_difference(comparison.difference),
        missing=missing_out(comparison.missing),
        withheld=list(comparison.withheld),
    )


def _control_quality(figures: ControlQuality) -> ControlQualityOut:
    return ControlQualityOut(
        control_type=figures.control_type,
        random_inspections=figures.random,
        targeted_inspections=figures.targeted,
        waiting_seconds=_comparison(figures.waiting_seconds),
        active_seconds=_comparison(figures.active_seconds),
        complete=_comparison(figures.complete),
        checklist_coverage=_comparison(figures.checklist_coverage),
        outcome_captured=_comparison(figures.outcome_captured),
        direct_openings=_comparison(figures.direct_openings),
    )


def quality_out(group: QualityGroup) -> QualityGroupOut:
    return QualityGroupOut(
        officers=group.officers,
        by_control_type=[_control_quality(item) for item in group.by_control_type],
    )
