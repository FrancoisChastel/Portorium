"""The Miettinen-Nurminen score interval for a ratio of two independent proportions.

For ``theta = p1 / p2``, the score statistic under the hypothesis ``p1 = theta * p2`` is

    T(theta) = (p1_hat - theta * p2_hat) / sqrt(N / (N - 1) * (q1 (1 - q1) / n1
                                                            + theta^2 q2 (1 - q2) / n2))

where ``q1 = theta * q2`` and ``q2`` are the maximum-likelihood proportions under the hypothesis
(the smaller root of a quadratic, below) and ``N = n1 + n2``. Without the factor ``N / (N - 1)``
it is Koopman's statistic. The interval is every ``theta`` with ``|T(theta)| <= z``: ``T``
decreases in ``theta``, so the bounds are where it crosses ``z`` and ``-z``.

It is defined where the log-ratio interval is not: with no event above, the lower bound is 0;
with no event below, there is no upper bound; with no event on either side the data say
nothing (0 to infinity). Counts may be effective counts that are not whole numbers.

The crossings are found by bisection on ``log theta``, after widening the bracket until the
score is on either side of the target. Bisection cannot diverge: it needs only that ``T`` is on
opposite sides of the target at the two ends. Pure: values in, values out.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from portorium.statistics.intervals import Interval, wilson, z_value

_LOG_LIMIT = 700.0
"""``exp(700)`` is about ``1e304``: beyond it, floats run out."""
_TOLERANCE = 1e-13
"""The bracket's width on ``log theta`` at which bisection stops: a relative error of 1e-13."""
_MAX_HALVINGS = 200


def _constrained(theta: float, x1: float, n1: float, x2: float, n2: float) -> tuple[float, float]:
    """The maximum-likelihood ``(p1, p2)`` under ``p1 = theta * p2``.

    ``p2`` is the smaller root of ``A p^2 + B p + C`` with ``A = N theta``,
    ``B = -(n1 theta + x1 + n2 + x2 theta)`` and ``C = x1 + x2``, written as
    ``2C / (-B + sqrt(B^2 - 4AC))`` so that it stays exact as ``theta`` goes to 0."""
    a = (n1 + n2) * theta
    b = -(n1 * theta + x1 + n2 + x2 * theta)
    c = x1 + x2
    p2 = 2 * c / (-b + math.sqrt(max(b * b - 4 * a * c, 0.0)))
    return theta * p2, p2


def score(theta: float, x1: float, n1: float, x2: float, n2: float) -> float:
    """Miettinen and Nurminen's score statistic for the ratio ``theta``."""
    q1, q2 = _constrained(theta, x1, n1, x2, n2)
    total = n1 + n2
    variance = (q1 * (1 - q1) / n1 + theta * theta * q2 * (1 - q2) / n2) * total / (total - 1)
    difference = x1 / n1 - theta * x2 / n2
    if variance <= 0:
        return 0.0 if difference == 0 else math.copysign(math.inf, difference)
    return difference / math.sqrt(variance)


def _crossing(statistic: Callable[[float], float], target: float, start: float) -> float:
    """The ``theta`` at which the decreasing ``statistic`` meets ``target``, from ``log
    theta = start``."""

    def at(log_theta: float) -> float:
        return statistic(math.exp(log_theta))

    low, high, step = start, start, 1.0
    while at(low) < target:
        low, step = low - step, step * 2
        if low < -_LOG_LIMIT:
            raise ArithmeticError("The score never reaches the target below.")
    step = 1.0
    while at(high) > target:
        high, step = high + step, step * 2
        if high > _LOG_LIMIT:
            raise ArithmeticError("The score never reaches the target above.")
    for _ in range(_MAX_HALVINGS):
        if high - low < _TOLERANCE:
            break
        middle = (low + high) / 2
        if at(middle) >= target:
            low = middle
        else:
            high = middle
    return math.exp((low + high) / 2)


def _check(x1: float, n1: float, x2: float, n2: float) -> None:
    if n1 <= 0 or n2 <= 0 or n1 + n2 <= 1 or not (0 <= x1 <= n1 and 0 <= x2 <= n2):
        raise ValueError("A ratio of proportions needs 0 <= events <= n, n > 0, on both sides.")


def ratio_interval(x1: float, n1: float, x2: float, n2: float, confidence: float) -> Interval:
    """The Miettinen-Nurminen interval for ``(x1 / n1) / (x2 / n2)``."""
    _check(x1, n1, x2, n2)
    if x1 == 0 and x2 == 0:
        return Interval(0.0, math.inf)
    z = z_value(confidence)

    def statistic(theta: float) -> float:
        return score(theta, x1, n1, x2, n2)

    finite = x1 > 0 and x2 > 0
    start = math.log((x1 / n1) / (x2 / n2)) if finite else 0.0
    lower = 0.0 if x1 == 0 else _crossing(statistic, z, start)
    upper = math.inf if x2 == 0 else _crossing(statistic, -z, start)
    return Interval(lower, upper)


def _mapped(relative_risk: float, flagged_share: float) -> float:
    """``RR / (s RR + 1 - s)``: the lift ``p_flagged / p_all`` of a ratio ``p_flagged /
    p_unflagged`` when a share ``s`` is flagged."""
    if relative_risk == 0.0:
        return 0.0
    if relative_risk == math.inf:
        return math.inf if flagged_share == 0.0 else 1.0 / flagged_share
    return relative_risk / (flagged_share * relative_risk + 1.0 - flagged_share)


def mapped_lift_interval(
    flagged: tuple[float, float],
    unflagged: tuple[float, float] | None,
    share: tuple[float, float],
    confidence: float,
) -> Interval:
    """An interval for the lift ``p_flagged / p_all`` within one group.

    ``flagged`` and ``unflagged`` are ``(events, n)`` of the two parts of the group, independent
    of each other; ``share`` is ``(flagged, n)`` of the group, effective counts when weighted.
    The ratio ``RR = p_flagged / p_unflagged`` gets Miettinen and Nurminen's interval (with no
    unflagged part, from Wilson's lower bound for ``p_flagged``, since ``p_unflagged <= 1``, to
    unbounded), the share ``s`` Wilson's, and the lift, which is monotone in each,
    takes its extremes over the four corners. It is conservative: both uncertainties are counted
    at full confidence."""
    if unflagged is None:
        # Nothing unflagged was seen, but its rate is at most 1, so RR is at least p_flagged.
        relative = Interval(wilson(*flagged, confidence).lower, math.inf)
    else:
        relative = ratio_interval(*flagged, *unflagged, confidence)
    shares = wilson(*share, confidence)
    corners = [
        _mapped(ratio, part)
        for ratio in (relative.lower, relative.upper)
        for part in (shares.lower, shares.upper)
    ]
    return Interval(min(corners), max(corners))
