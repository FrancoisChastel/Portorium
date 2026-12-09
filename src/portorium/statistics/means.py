"""Welch's interval for the difference of two means, and Student's t quantile it needs.

Welch's interval does not assume the two groups have the same spread:

    difference ± t(1 - alpha/2, df) * sqrt(s1^2/n1 + s2^2/n2)

with the Welch-Satterthwaite degrees of freedom
``df = (s1^2/n1 + s2^2/n2)^2 / ((s1^2/n1)^2/(n1 - 1) + (s2^2/n2)^2/(n2 - 1))``.

The t quantile is found by bisection on the t distribution function, written with the
regularised incomplete beta function, ``P(T <= t) = 1 - I_x(df/2, 1/2) / 2`` for ``t >= 0`` and
``x = df / (df + t^2)``. The incomplete beta function is evaluated by its continued fraction
(modified Lentz's method). Pure: values in, values out.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from portorium.statistics.intervals import Difference

_TINY = 1e-300
_EPSILON = 1e-15
_MAX_TERMS = 500
_MAX_HALVINGS = 200


@dataclass(frozen=True, slots=True)
class Sample:
    n: int
    mean: float
    variance: float
    """The sample variance, divided by ``n - 1``; 0 for a single value."""


def summarise(values: Sequence[float]) -> Sample:
    if not values:
        raise ValueError("A sample needs at least one value.")
    n = len(values)
    mean = math.fsum(values) / n
    squares = math.fsum((value - mean) ** 2 for value in values)
    return Sample(n=n, mean=mean, variance=squares / (n - 1) if n > 1 else 0.0)


def _continued_fraction(a: float, b: float, x: float) -> float:
    """The continued fraction of the incomplete beta function (Numerical Recipes' ``betacf``)."""

    def guarded(value: float) -> float:
        return _TINY if abs(value) < _TINY else value

    c, d = 1.0, 1.0 / guarded(1.0 - (a + b) * x / (a + 1.0))
    fraction = d
    for m in range(1, _MAX_TERMS):
        even = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m))
        d = 1.0 / guarded(1.0 + even * d)
        c = guarded(1.0 + even / c)
        fraction *= d * c
        odd = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))
        d = 1.0 / guarded(1.0 + odd * d)
        c = guarded(1.0 + odd / c)
        fraction *= d * c
        if abs(d * c - 1.0) < _EPSILON:
            return fraction
    raise ArithmeticError("The incomplete beta function did not converge.")


def _incomplete_beta(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function ``I_x(a, b)``."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _continued_fraction(a, b, x) / a
    return 1.0 - front * _continued_fraction(b, a, 1.0 - x) / b


def _t_distribution(t: float, degrees: float) -> float:
    """``P(T <= t)`` for ``t >= 0``."""
    return 1.0 - _incomplete_beta(degrees / 2, 0.5, degrees / (degrees + t * t)) / 2


def t_quantile(probability: float, degrees: float) -> float:
    """The ``probability`` quantile of Student's t with ``degrees`` of freedom, for
    ``0.5 <= probability < 1``."""
    if not 0.5 <= probability < 1.0 or degrees <= 0:
        raise ValueError("The t quantile needs 0.5 <= probability < 1 and degrees > 0.")
    if probability == 0.5:
        return 0.0
    low, high = 0.0, 1.0
    while _t_distribution(high, degrees) < probability:
        low, high = high, high * 2
    for _ in range(_MAX_HALVINGS):
        middle = (low + high) / 2
        if middle in (low, high):
            break
        if _t_distribution(middle, degrees) < probability:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def welch_difference(first: Sample, second: Sample, confidence: float) -> Difference:
    """Welch's interval for ``first.mean - second.mean``."""
    if first.n < 2 or second.n < 2:
        raise ValueError("Welch's interval needs at least two values in each sample.")
    value = first.mean - second.mean
    first_part, second_part = first.variance / first.n, second.variance / second.n
    spread = first_part + second_part
    if spread == 0:
        return Difference(value=value, lower=value, upper=value)
    degrees = spread**2 / (first_part**2 / (first.n - 1) + second_part**2 / (second.n - 1))
    half_width = t_quantile(0.5 + confidence / 2, degrees) * math.sqrt(spread)
    return Difference(value=value, lower=value - half_width, upper=value + half_width)
