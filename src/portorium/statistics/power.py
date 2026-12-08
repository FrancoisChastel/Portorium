"""How many random inspections a base rate needs, and how precise a number of them makes it.

The precision is the half-width of Wilson's interval, the interval shown with every base rate,
at the expected rate: ``(upper - lower) / 2``. It shrinks as inspections grow, so the number
needed is the smallest that reaches the target, found by doubling and then halving. The counts
are of inspections with a usable result: divide by the response rate for the number of random
selections, and by the sampling rate for the number of declarations.

Pure: values in, values out.
"""

from __future__ import annotations

from portorium.statistics.intervals import wilson

MAX_INSPECTIONS = 1_000_000_000


def _check_share(share: float) -> None:
    if not 0.0 <= share <= 1.0:
        raise ValueError("The expected base rate must be between 0 and 1.")


def half_width(share: float, inspections: int, confidence: float) -> float:
    """Half the width of Wilson's interval for ``share`` measured on ``inspections``."""
    _check_share(share)
    if inspections < 1:
        raise ValueError("The number of inspections must be at least 1.")
    interval = wilson(share * inspections, inspections, confidence)
    return (interval.upper - interval.lower) / 2


def required_inspections(share: float, target: float, confidence: float) -> int:
    """The fewest inspections that measure ``share`` to within ``target`` either side."""
    _check_share(share)
    if not 0.0 < target < 0.5:
        raise ValueError("The half-width must be strictly between 0 and 0.5.")
    high = 1
    while half_width(share, high, confidence) > target:
        high *= 2
        if high > MAX_INSPECTIONS:
            raise ValueError("The half-width asked for needs more inspections than counted.")
    low = high // 2
    while high - low > 1:
        middle = (low + high) // 2
        if half_width(share, middle, confidence) > target:
            low = middle
        else:
            high = middle
    return high
