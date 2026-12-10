"""Figures, and the minimum below which none is shown.

A figure rests on one or two **cells**: groups of inspections with a usable result, such as the
flagged declarations inspected, or the random checks of one control type. Every cell must hold
the minimum number of inspections (30 by default); a cell of random checks, which gives a base
rate, must also hold the minimum number of irregularities (10). A census needs no irregularity: a
rule whose 500 flagged declarations were all clean must be shown, not hidden. Below that, the
answer is ``NotEnough``, with what each cell is missing, and no value: a share of 1 in 3 is not a
finding. The minimum is a deployment setting; no request can lower it.

Outside the random control type of the policies the members were drawn under, the answer about
a base rate, a lift or a recall is ``NoRandomReference``: the random checks performed there are
those something sent to a stricter control, not a random sample. More of them would not help.

A shown figure always carries its interval, the method that gave it, and the counts it rests
on: events, n, Kish's effective n when weighted, and the response rate of the group it was
drawn from. Nothing here combines two rules or two signals: each figure is about one.

Pure: values in, values out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from portorium.statistics.intervals import Share, wilson

Weighting = Literal["inverse_rate", "unweighted"]
WILSON = "wilson"
MIETTINEN_NURMINEN = "miettinen_nurminen"
MIETTINEN_NURMINEN_UNFLAGGED = "miettinen_nurminen_unflagged"
NEWCOMBE = "newcombe"
WELCH = "welch"
T_INTERVAL = "t"


@dataclass(frozen=True, slots=True)
class Minimum:
    irregularities: int
    inspections: int


@dataclass(frozen=True, slots=True)
class Config:
    """The deployment's statistics settings, as the pure functions take them."""

    weighting: Weighting
    confidence: float
    minimum: Minimum


@dataclass(frozen=True, slots=True)
class Cell:
    """A group of inspections a figure rests on."""

    name: str
    inspections: int
    irregularities: int
    needs_irregularities: bool = True
    """A census needs inspections only; random checks need irregularities as well."""


@dataclass(frozen=True, slots=True)
class Missing:
    """What a cell lacks to reach the minimum; 0 for what it already has."""

    cell: str
    irregularities: int
    inspections: int


@dataclass(frozen=True, slots=True)
class Rate:
    """A plain share with Wilson's interval: a response rate, or a share of inspections.
    ``value``, ``lower`` and ``upper`` are ``None`` when ``n`` is 0."""

    events: int
    n: int
    value: float | None
    lower: float | None
    upper: float | None


@dataclass(frozen=True, slots=True)
class Count:
    """What a shown figure rests on."""

    name: str
    events: int
    n: int
    effective_n: float | None
    """Kish's effective sample size when the figure is weighted, ``None`` otherwise."""
    response: Rate | None
    inconclusive: Rate | None = None
    """Inconclusive reports in the cell, of all its performed ones: non-response, counted apart."""


@dataclass(frozen=True, slots=True)
class Shown:
    value: float
    lower: float
    upper: float
    method: str
    counts: tuple[Count, ...]


@dataclass(frozen=True, slots=True)
class NotEnough:
    """Not enough inspections yet: what each short cell is missing."""

    method: str
    missing: tuple[Missing, ...]


@dataclass(frozen=True, slots=True)
class NoRandomReference:
    """No random check is a random sample at this control type: no base rate, lift or recall."""

    method: str


Figure = Shown | NotEnough | NoRandomReference


def rate(events: int, n: int, confidence: float) -> Rate:
    if n == 0:
        return Rate(events=events, n=0, value=None, lower=None, upper=None)
    interval = wilson(events, n, confidence)
    return Rate(events, n, events / n, interval.lower, interval.upper)


def missing(cells: Sequence[Cell], minimum: Minimum) -> tuple[Missing, ...]:
    """The cells below the minimum, with what each lacks."""
    short = []
    for cell in cells:
        needed = minimum.irregularities if cell.needs_irregularities else 0
        lacking = Missing(
            cell=cell.name,
            irregularities=max(0, needed - cell.irregularities),
            inspections=max(0, minimum.inspections - cell.inspections),
        )
        if lacking.irregularities or lacking.inspections:
            short.append(lacking)
    return tuple(short)


def share_count(
    name: str,
    share: Share,
    weighted: bool,
    response: Rate | None,
    inconclusive: Rate | None = None,
) -> Count:
    return Count(
        name=name,
        events=share.events,
        n=share.n,
        effective_n=share.effective_n if weighted else None,
        response=response,
        inconclusive=inconclusive,
    )


def selectivity(flagged: int, evaluated: int, confidence: float) -> Shown | None:
    """The share of decided versions a rule or threshold flagged, of those it was evaluated
    on; ``None`` before it was evaluated. It counts decisions, not inspections: no minimum."""
    if evaluated == 0:
        return None
    interval = wilson(flagged, evaluated, confidence)
    count = Count("evaluated", flagged, evaluated, None, None)
    return Shown(flagged / evaluated, interval.lower, interval.upper, WILSON, (count,))


def shown_share(share: Share, count: Count, confidence: float) -> Shown:
    """A share with Wilson's interval on its sample size, Kish's effective one when ``count``
    is weighted. The caller has checked the minimum."""
    n = count.effective_n if count.effective_n is not None else float(share.n)
    interval = wilson(min(n, share.value * n), n, confidence)
    return Shown(share.value, interval.lower, interval.upper, WILSON, (count,))
