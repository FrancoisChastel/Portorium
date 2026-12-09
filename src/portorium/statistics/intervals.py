"""Intervals for proportions.

- **Wilson's score interval** for ``events`` out of ``n``. It is defined at no event and at every
  event, unlike the textbook ``p ± z·sqrt(p(1-p)/n)``. ``n`` may be an effective sample size
  that is not a whole number.
- **Kish's effective sample size** ``(Σw)² / Σw²``: how many unweighted observations a weighted
  sample is worth. A weighted share gets Wilson's interval on it.
- **Newcombe's hybrid score interval** for the difference of two independent proportions
  (method 10 of Newcombe, 1998), built from their two Wilson intervals.

Pure: values in, values out.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import NormalDist


@dataclass(frozen=True, slots=True)
class Interval:
    lower: float
    upper: float
    """``math.inf`` when the data set no upper bound (a ratio whose denominator saw no event)."""


@dataclass(frozen=True, slots=True)
class Share:
    """A weighted share: its value, Kish's effective sample size, and the raw counts."""

    value: float
    effective_n: float
    events: int
    n: int


@dataclass(frozen=True, slots=True)
class Difference:
    value: float
    lower: float
    upper: float


def z_value(confidence: float) -> float:
    """The two-sided standard normal quantile: 1.96 for 0.95."""
    if not 0.0 < confidence < 1.0:
        raise ValueError("The confidence level must be strictly between 0 and 1.")
    return NormalDist().inv_cdf(0.5 + confidence / 2)


def wilson(events: float, n: float, confidence: float) -> Interval:
    """Wilson's score interval for the proportion ``events / n``."""
    if n <= 0 or not 0 <= events <= n:
        raise ValueError("Wilson's interval needs 0 <= events <= n and n > 0.")
    z = z_value(confidence)
    share = events / n
    spread = z * z / n
    centre = (share + spread / 2) / (1 + spread)
    half_width = z / (1 + spread) * math.sqrt(share * (1 - share) / n + spread / (4 * n))
    # At no event and at every event the bounds are exactly 0 and 1; rounding would miss them.
    lower = 0.0 if events == 0 else max(0.0, centre - half_width)
    upper = 1.0 if events == n else min(1.0, centre + half_width)
    return Interval(lower, upper)


def effective_size(weights: Iterable[float]) -> float:
    """Kish's effective sample size of ``weights``; 0 for none."""
    listed = list(weights)
    squares = sum(weight * weight for weight in listed)
    if squares == 0:
        return 0.0
    return sum(listed) ** 2 / squares


def weighted_share(observations: Sequence[tuple[float, bool]]) -> Share:
    """The weighted share of ``(weight, event)`` observations that are events."""
    if not observations:
        raise ValueError("A share needs at least one observation.")
    total = sum(weight for weight, _ in observations)
    of_events = sum(weight for weight, event in observations if event)
    return Share(
        value=of_events / total,
        effective_n=effective_size(weight for weight, _ in observations),
        events=sum(1 for _, event in observations if event),
        n=len(observations),
    )


def newcombe_difference(
    first_events: float, first_n: float, second_events: float, second_n: float, confidence: float
) -> Difference:
    """Newcombe's hybrid score interval for ``first_events/first_n - second_events/second_n``."""
    first, second = first_events / first_n, second_events / second_n
    first_interval = wilson(first_events, first_n, confidence)
    second_interval = wilson(second_events, second_n, confidence)
    below = math.hypot(first - first_interval.lower, second_interval.upper - second)
    above = math.hypot(first_interval.upper - first, second - second_interval.lower)
    value = first - second
    return Difference(value=value, lower=max(-1.0, value - below), upper=min(1.0, value + above))
