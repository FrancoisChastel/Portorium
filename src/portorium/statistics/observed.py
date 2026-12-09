"""Inspections as figures count them, and the random checks with their weights.

An ``Observed`` is one performed inspection: its control type performed, its weight, whether it
was usable (not inconclusive), whether it found an irregularity, a material one, whether the rule
or threshold being measured flagged it, and, for a random check, whether it was performed at the
random control type of the policy it was drawn under, the only control type where it is a random
reference.

``draw`` weighs the control group once per request: each member, its report about the version
drawn, and its weight (``weights``), with the response counted per segment over every member.
``observe`` then keeps, for one rule version or threshold, the members it could have flagged
(those with a version, up to the one inspected, decided where it was evaluated), and marks those
it flagged at the version inspected or an earlier one. When it could have flagged them all, the
weights of ``draw`` stand; otherwise the response is counted again over the members it could have
flagged, so the weights and the segments left out are those of its own period.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from portorium.statistics.figures import (
    WILSON,
    Cell,
    Config,
    Figure,
    NotEnough,
    Rate,
    Weighting,
    missing,
    rate,
    share_count,
    shown_share,
)
from portorium.statistics.intervals import Share, weighted_share
from portorium.statistics.units import DeclarationRow, Evaluated, FlagKey, Member, Report
from portorium.statistics.weights import segment_responses, unrepresented, weight


@dataclass(frozen=True, slots=True)
class Observed:
    control_type: str
    weight: float
    """0 for an inconclusive report, which no share counts."""
    usable: bool
    irregular: bool
    material_irregularity: bool
    flagged: bool
    reference: bool
    """A random check performed at its policy's random control type."""


Event = Callable[[Observed], bool]


@dataclass(frozen=True, slots=True)
class DrawnMember:
    row: DeclarationRow
    member: Member
    report: Report | None
    """The report about the version drawn, usable or inconclusive; ``None`` for non-response."""
    observed: Observed | None
    """Its inspection as figures count it, not flagged; ``None`` for non-response."""


@dataclass(frozen=True, slots=True)
class Drawn:
    """The control group in a segment (or every segment), weighted once per request."""

    members: tuple[DrawnMember, ...]
    unrepresented: tuple[str, ...]
    random_control_types: frozenset[str]
    """The random control types of the policies the members were drawn under: the only control
    types where a random reference exists."""
    weighting: Weighting
    rule_sets: frozenset[str] = frozenset()
    """Every rule set the members' versions were decided under."""
    policies: frozenset[int] = frozenset()
    """Every policy version the members' versions were decided under."""
    undecided: bool = False
    """A member has no decided version, so nothing could have flagged it."""

    @property
    def weighted(self) -> bool:
        return self.weighting == "inverse_rate"

    def all_evaluated_by(self, evaluated: Evaluated) -> bool:
        """Every member had every version decided where ``evaluated`` holds: all are eligible.
        Never true of a member with no decided version."""
        if self.undecided:
            return False
        return self.rule_sets <= evaluated.rule_sets or self.policies <= evaluated.policies


@dataclass(frozen=True, slots=True)
class Observations:
    """The members one rule version or threshold could have flagged."""

    observed: list[Observed]
    response: Rate
    """Usable reports, of those members."""
    unrepresented: tuple[str, ...]
    """Segments where those members never responded."""


def irregular(observed: Observed) -> bool:
    return observed.irregular


def material_irregularity(observed: Observed) -> bool:
    return observed.material_irregularity


def usable(observed: Sequence[Observed]) -> list[Observed]:
    return [item for item in observed if item.usable]


def cell(
    name: str, observed: Sequence[Observed], event: Event, needs_irregularities: bool = True
) -> Cell:
    counted = usable(observed)
    events = sum(1 for item in counted if event(item))
    return Cell(name, len(counted), events, needs_irregularities)


def share(observed: Sequence[Observed], event: Event) -> Share:
    return weighted_share([(item.weight, event(item)) for item in usable(observed)])


def effective(counted: Share, weighted: bool) -> tuple[float, float]:
    """A share's events and n, Kish's effective ones when weighted, for a ratio interval."""
    n = counted.effective_n if weighted else float(counted.n)
    return counted.value * n, n


def inconclusive_rate(observed: Sequence[Observed], confidence: float) -> Rate:
    """The inconclusive reports of a cell, of all its performed reports."""
    return rate(sum(not item.usable for item in observed), len(observed), confidence)


def proportion(
    observed: Sequence[Observed],
    event: Event,
    name: str,
    response: Rate | None,
    weighted: bool,
    config: Config,
    needs_irregularities: bool = True,
) -> Figure:
    """The (weighted) share of the usable ``observed`` that are events, if their cell meets the
    minimum."""
    short = missing([cell(name, observed, event, needs_irregularities)], config.minimum)
    if short:
        return NotEnough(WILSON, short)
    counted = share(observed, event)
    unclear = inconclusive_rate(observed, config.confidence)
    count = share_count(name, counted, weighted, response, unclear)
    return shown_share(counted, count, config.confidence)


def in_segment(segment: str | None, of: str) -> bool:
    return segment is None or segment == of


def draw(rows: Sequence[DeclarationRow], segment: str | None, config: Config) -> Drawn:
    """The members drawn in ``segment`` (every segment when ``None``), each with its report and
    weight."""
    members = [
        (row, row.member, row.member_report())
        for row in rows
        if row.member is not None and in_segment(segment, row.member.segment)
    ]
    responses = segment_responses(
        (member.segment, report is not None and report.usable) for _, member, report in members
    )
    drawn = []
    for row, member, report in members:
        responds = report is not None and report.usable
        weight_of = (
            weight(member.rate, responses[member.segment], config.weighting) if responds else 0.0
        )
        observed = None if report is None else _observed(member, report, weight_of)
        drawn.append(DrawnMember(row, member, report, observed))
    decided = [version for _, member, _ in members for version in member.decided]
    return Drawn(
        members=tuple(drawn),
        unrepresented=unrepresented(responses),
        random_control_types=frozenset(member.random_control_type for _, member, _ in members),
        weighting=config.weighting,
        rule_sets=frozenset(version.rule_set for version in decided),
        policies=frozenset(version.policy_version for version in decided),
        undecided=any(not member.decided for _, member, _ in members),
    )


def _observed(member: Member, report: Report, weight_of: float) -> Observed:
    return Observed(
        control_type=report.control_performed,
        weight=weight_of,
        usable=report.usable,
        irregular=report.irregular,
        material_irregularity=report.material_irregularity,
        flagged=False,
        reference=report.control_performed == member.random_control_type,
    )


def _flagged(item: DrawnMember, base: Observed, key: FlagKey | None, weight_of: float) -> Observed:
    report = item.report
    flagged = (
        key is not None
        and report is not None
        and key in item.row.flags
        and item.row.flagged_before(key, report)
    )
    if not flagged and weight_of == base.weight:
        return base
    return replace(base, flagged=flagged, weight=weight_of)


def _reweighed(eligible: list[DrawnMember], drawn: Drawn) -> tuple[list[float], tuple[str, ...]]:
    """The weights of ``eligible``, with the response counted over them alone."""
    responses = segment_responses(
        (item.member.segment, item.report is not None and item.report.usable) for item in eligible
    )
    weights = [
        weight(item.member.rate, responses[item.member.segment], drawn.weighting)
        if item.report is not None and item.report.usable
        else 0.0
        for item in eligible
    ]
    return weights, unrepresented(responses)


def observe(
    drawn: Drawn, key: FlagKey | None, evaluated: Evaluated | None, confidence: float
) -> Observations:
    """The members ``key`` could have flagged (all of them when ``evaluated`` is ``None``)."""
    if evaluated is None or drawn.all_evaluated_by(evaluated):
        eligible = list(drawn.members)
        weights = [item.observed.weight if item.observed else 0.0 for item in eligible]
        left_out = drawn.unrepresented
    else:
        eligible = [item for item in drawn.members if item.row.evaluated_by(evaluated, item.report)]
        weights, left_out = _reweighed(eligible, drawn)
    observed = [
        _flagged(item, item.observed, key, weight_of)
        for item, weight_of in zip(eligible, weights, strict=True)
        if item.observed is not None
    ]
    response = rate(len(usable(observed)), len(eligible), confidence)
    return Observations(observed, response, left_out)


def census_of(report: Report) -> Observed:
    return Observed(
        control_type=report.control_performed,
        weight=1.0,
        usable=report.usable,
        irregular=report.irregular,
        material_irregularity=report.material_irregularity,
        flagged=True,
        reference=False,
    )


def control_types(*groups: Sequence[Observed]) -> list[str]:
    """Every control type performed in ``groups``, in alphabetical order."""
    return sorted({item.control_type for group in groups for item in group})
