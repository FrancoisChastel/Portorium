"""The figures of one rule version or signal threshold, within each control type performed.

Two ways of measuring lift (ADR 0007):

- **hybrid**, the default. Precision is a census: every declaration the rule flagged and whose
  latest report is of the version it flagged or a later one, with a usable result. It is divided
  by the control group's irregularity rate within the same control type performed, since a
  documentary check finds less than a physical one. The interval is Miettinen and Nurminen's, the
  control group's counts being Kish's effective counts when weighted. The two groups share the
  random checks the rule flagged; that makes the interval wider than it needs to be, never
  narrower.
- **control_group**, for a rule that recommends the default channel, whose flagged declarations
  are not all inspected. Only random checks count: the flagged ones against all of them. Its
  interval maps Miettinen and Nurminen's interval for flagged against unflagged random checks
  (two independent groups) through ``lift = RR / (s RR + 1 - s)``, taking the extremes over
  Wilson's interval for the share flagged ``s``: conservative.

**The random reference.** Random checks are a random sample only at the control type their policy
gives them. Elsewhere they are the members something sent to a stricter control, so at any other
control type the base rate, the lift and the recall are ``NoRandomReference``; the census
precision stands. Within the random control type, the lift compares the declarations the rule
flagged with those that nothing sent to a stricter control.

**What the rule could have flagged.** Only the random checks with a version, up to the one
inspected, decided while the rule version (or threshold) was evaluated count for it, and one
counts as flagged only if a version up to the one inspected was flagged. So a version published
mid-period is measured on its own period.

Recall, the weighted share of irregular random checks the rule flagged, is always measured on the
control group. Every figure is computed twice: counting every irregularity, and counting only
material irregularities (an infraction of medium or high severity).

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
    NoRandomReference,
    NotEnough,
    Rate,
    Shown,
    missing,
    rate,
    share_count,
    shown_share,
)
from portorium.statistics.intervals import effective_size, weighted_share
from portorium.statistics.observed import (
    Drawn,
    Event,
    Observed,
    cell,
    census_of,
    control_types,
    effective,
    in_segment,
    inconclusive_rate,
    irregular,
    material_irregularity,
    observe,
    proportion,
    share,
    usable,
)
from portorium.statistics.ratio import mapped_lift_interval, ratio_interval
from portorium.statistics.units import DeclarationRow, Evaluated, FlagKey

Method = Literal["hybrid", "control_group"]
Reference = Literal["random", "sent_past", "none"]
"""Whether random checks at a control type are a reference: ``random``; one the flags never reach
because they are sent to a stricter control, ``sent_past``; none at all, ``none``."""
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
    material_irregularity: Figures
    """Counting only infractions of medium or high severity."""


@dataclass(frozen=True, slots=True)
class FlagPerformance:
    method: Method
    flagged: int
    """Declarations flagged at any version decided by ``as_of``."""
    census_response: Rate | None
    """Flagged declarations with a usable report, of all flagged; ``None`` for the
    control-group method, which has no census."""
    control_group_response: Rate
    """Usable reports, of the random checks the rule could have flagged."""
    unrepresented: tuple[str, ...]
    """Segments whose members never responded, left out of every weighted figure."""
    by_control_type: tuple[ControlTypeFigures, ...]


@dataclass(frozen=True, slots=True)
class _Context:
    method: Method
    census_response: Rate | None
    control_group_response: Rate
    config: Config
    weighted: bool


def method_for(channel: str, default_channels: Iterable[str]) -> Method:
    """``control_group`` for a rule or threshold that recommends the default channel of a
    policy it flagged under: its flagged declarations are not all inspected."""
    return "control_group" if channel in set(default_channels) else "hybrid"


def _precision(
    census: list[Observed], random: list[Observed], event: Event, at: _Context
) -> Figure:
    if at.method == "hybrid":
        return proportion(census, event, CENSUS, at.census_response, False, at.config, False)
    flagged = [item for item in random if item.flagged]
    response = at.control_group_response
    return proportion(
        flagged, event, FLAGGED_CONTROL_GROUP, response, at.weighted, at.config, False
    )


def _base_rate(random: list[Observed], event: Event, at: _Context) -> Figure:
    response = at.control_group_response
    return proportion(random, event, CONTROL_GROUP, response, at.weighted, at.config)


def _hybrid_lift(
    census: list[Observed], random: list[Observed], event: Event, at: _Context
) -> Figure:
    cells = [cell(CENSUS, census, event, False), cell(CONTROL_GROUP, random, event)]
    short = missing(cells, at.config.minimum)
    if short:
        return NotEnough(MIETTINEN_NURMINEN, short)
    precision, base = share(census, event), share(random, event)
    interval = ratio_interval(
        precision.events, precision.n, *effective(base, at.weighted), at.config.confidence
    )
    confidence = at.config.confidence
    counts = (
        share_count(
            CENSUS, precision, False, at.census_response, inconclusive_rate(census, confidence)
        ),
        share_count(
            CONTROL_GROUP,
            base,
            at.weighted,
            at.control_group_response,
            inconclusive_rate(random, confidence),
        ),
    )
    value = precision.value / base.value
    return Shown(value, interval.lower, interval.upper, MIETTINEN_NURMINEN, counts)


def _share_flagged(random: list[Observed], weighted: bool) -> tuple[float, float]:
    """The flagged share of usable random checks, as ``(flagged, n)``, effective when weighted."""
    counted = usable(random)
    if not weighted:
        return float(sum(item.flagged for item in counted)), float(len(counted))
    total = sum(item.weight for item in counted)
    flagged = sum(item.weight for item in counted if item.flagged)
    n = effective_size(item.weight for item in counted)
    return flagged / total * n, n


def _control_group_lift(random: list[Observed], event: Event, at: _Context) -> Figure:
    flagged = [item for item in random if item.flagged]
    unflagged = [item for item in usable(random) if not item.flagged]
    cells = [cell(FLAGGED_CONTROL_GROUP, flagged, event, False), cell(CONTROL_GROUP, random, event)]
    short = missing(cells, at.config.minimum)
    if short:
        return NotEnough(MIETTINEN_NURMINEN_UNFLAGGED, short)
    flagged_rate, base = share(flagged, event), share(random, event)
    response, confidence = at.control_group_response, at.config.confidence
    counts = (
        share_count(
            FLAGGED_CONTROL_GROUP,
            flagged_rate,
            at.weighted,
            response,
            inconclusive_rate(flagged, confidence),
        ),
        share_count(
            CONTROL_GROUP, base, at.weighted, response, inconclusive_rate(random, confidence)
        ),
    )
    others = effective(share(unflagged, event), at.weighted) if unflagged else None
    interval = mapped_lift_interval(
        effective(flagged_rate, at.weighted),
        others,
        _share_flagged(random, at.weighted),
        confidence,
    )
    value = flagged_rate.value / base.value
    return Shown(value, interval.lower, interval.upper, MIETTINEN_NURMINEN_UNFLAGGED, counts)


def _recall(random: list[Observed], event: Event, at: _Context) -> Figure:
    short = missing([cell(CONTROL_GROUP, random, event)], at.config.minimum)
    if short:
        return NotEnough(WILSON, short)
    found = [item for item in usable(random) if event(item)]
    counted = weighted_share([(item.weight, item.flagged) for item in found])
    count = share_count(IRREGULAR_CONTROL_GROUP, counted, at.weighted, at.control_group_response)
    return shown_share(counted, count, at.config.confidence)


def _figures(
    census: list[Observed],
    random: list[Observed],
    reference: Reference,
    event: Event,
    at: _Context,
) -> Figures:
    hybrid = at.method == "hybrid"
    lift_method = MIETTINEN_NURMINEN if hybrid else MIETTINEN_NURMINEN_UNFLAGGED
    if reference == "none":
        precision = _precision(census, random, event, at) if hybrid else NoRandomReference(WILSON)
        nothing = NoRandomReference(WILSON)
        return Figures(precision, nothing, NoRandomReference(lift_method), nothing)
    recall = NoRandomReference(WILSON) if reference == "sent_past" else _recall(random, event, at)
    return Figures(
        precision=_precision(census, random, event, at),
        base_rate=_base_rate(random, event, at),
        lift=_hybrid_lift(census, random, event, at)
        if hybrid
        else _control_group_lift(random, event, at),
        recall=recall,
    )


def _census(
    rows: Sequence[DeclarationRow], key: FlagKey, segment: str | None, confidence: float
) -> tuple[int, list[Observed], Rate]:
    flagged = [
        row for row in rows if key in row.flags and in_segment(segment, row.flags[key].segment)
    ]
    reports = [row.census_report(key) for row in flagged]
    census = [census_of(report) for report in reports if report is not None]
    return len(flagged), census, rate(len(usable(census)), len(flagged), confidence)


def flagged_by(rows: Sequence[DeclarationRow]) -> dict[FlagKey, list[DeclarationRow]]:
    """The rows each rule version or threshold flagged, so a page of them reads its own."""
    found: dict[FlagKey, list[DeclarationRow]] = {}
    for row in rows:
        for key in row.flags:
            found.setdefault(key, []).append(row)
    return found


def flag_performance(
    rows: Sequence[DeclarationRow],
    drawn: Drawn,
    key: FlagKey,
    method: Method,
    evaluated: Evaluated,
    segment: str | None,
    config: Config,
    sent_past: frozenset[str] = frozenset(),
) -> FlagPerformance:
    """The figures of the rule version or threshold ``key``, evaluated where ``evaluated``
    says, within ``segment`` when given: the census of what it flagged there (among ``rows``,
    which may be only those ``flagged_by`` gives for ``key``), and the members ``drawn`` there
    that it could have flagged. ``sent_past`` are the random control types weaker than the one
    ``key`` recommends: its flagged random checks are mostly checked past them, so its recall
    there cannot be measured and is withheld. (One outranked by a rule of a stricter channel with
    a weaker control type may still be checked at the random control type.)"""
    members = observe(drawn, key, evaluated, config.confidence)
    census_response: Rate | None
    flagged, census, census_response = _census(rows, key, segment, config.confidence)
    if method != "hybrid":
        census, census_response = [], None
    at = _Context(method, census_response, members.response, config, drawn.weighted)
    by_type = []
    for control_type in control_types(census, members.observed):
        within = [item for item in census if item.control_type == control_type]
        random = [
            item
            for item in members.observed
            if item.control_type == control_type and item.reference
        ]
        reference: Reference = (
            "none"
            if control_type not in drawn.random_control_types
            else "sent_past"
            if control_type in sent_past
            else "random"
        )
        by_type.append(
            ControlTypeFigures(
                control_type=control_type,
                all=_figures(within, random, reference, irregular, at),
                material_irregularity=_figures(
                    within, random, reference, material_irregularity, at
                ),
            )
        )
    return FlagPerformance(
        method=method,
        flagged=flagged,
        census_response=census_response,
        control_group_response=members.response,
        unrepresented=members.unrepresented,
        by_control_type=tuple(by_type),
    )
