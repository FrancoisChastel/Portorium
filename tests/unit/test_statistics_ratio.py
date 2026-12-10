"""The Miettinen-Nurminen score interval for a ratio of two independent proportions.

Worked by hand: 10 irregularities in 40 flagged inspections (p1 = 0.25) against 5 in 100 random
ones (p2 = 0.05), so the ratio is 5. At the lower bound theta = 1.885039, under p1 = theta * p2,
the maximum-likelihood p2 is the smaller root of A p^2 + B p + C = 0 with

    A = (n1 + n2) theta            = 140 * 1.885039                       = 263.9054
    B = -(n1 theta + x1 + n2 + x2 theta) = -(75.4016 + 10 + 100 + 9.4252) = -194.8267
    C = x1 + x2                    = 15

so p2 = (194.8267 - sqrt(22123.13)) / (2 * 263.9054) = (194.8267 - 148.7385) / 527.8108 = 0.087320
and p1 = theta * p2 = 0.164601. The variance, with Miettinen and Nurminen's factor N / (N - 1):

    (0.164601 * 0.835399 / 40 + 1.885039^2 * 0.087320 * 0.912680 / 100) * 140 / 139 = 0.00631465

and the score (0.25 - 1.885039 * 0.05) / sqrt(0.00631465) = 0.155748 / 0.079465 = 1.959964, the
95% normal quantile. At the upper bound 13.250890 the same steps give p2 = 0.022576,
p1 = 0.299159, a variance of 0.04430425 and a score of -1.959964. So the interval is 1.885 to
13.251.
"""

from __future__ import annotations

import math

import pytest
from statsmodels.stats.proportion import confint_proportions_2indep

from portorium.statistics.intervals import z_value
from portorium.statistics.ratio import ratio_interval, score


def test_the_worked_example_gives_the_bounds_computed_by_hand() -> None:
    interval = ratio_interval(10, 40, 5, 100, 0.95)

    assert interval.lower == pytest.approx(1.885039, abs=1e-6)
    assert interval.upper == pytest.approx(13.250890, abs=1e-6)
    assert score(1.885039, 10, 40, 5, 100) == pytest.approx(1.959964, abs=1e-5)


@pytest.mark.parametrize(
    "counts",
    [
        (10, 40, 5, 100),
        (7, 34, 1, 34),
        (40, 40, 5, 100),
        (0, 40, 5, 100),
        (1, 1000, 30, 1000),
        (12, 30, 25, 400),
        (300, 1000, 30, 1000),
    ],
    ids=[
        "ordinary",
        "one-event-below",
        "every-event-above",
        "no-event-above",
        "rare",
        "gated",
        "big",
    ],
)
@pytest.mark.parametrize("confidence", [0.8, 0.95, 0.99])
def test_the_interval_matches_statsmodels(
    counts: tuple[int, int, int, int], confidence: float
) -> None:
    """``statsmodels`` solves Nam's cubic in closed form; this solves the score equation
    numerically. Two independent implementations of the same interval."""
    expected = confint_proportions_2indep(
        *counts, compare="ratio", method="score", alpha=1 - confidence
    )

    interval = ratio_interval(*counts, confidence)

    assert interval.lower == pytest.approx(max(0.0, float(expected[0])), rel=1e-7, abs=1e-12)
    assert interval.upper == pytest.approx(float(expected[1]), rel=1e-7)


@pytest.mark.parametrize(
    "counts",
    [(10, 40, 100, 100), (30, 30, 30, 30), (40, 40, 100, 100), (1, 40, 100, 100)],
    ids=["every-event-below", "every-event-on-both", "all-and-all", "one-and-all"],
)
def test_where_statsmodels_breaks_the_bounds_still_solve_the_score_equation(
    counts: tuple[int, int, int, int],
) -> None:
    """Nam's cubic loses its roots when the second group has every event (statsmodels 0.15
    answers 0.7857 to 0.7857 for 10/40 against 100/100, and complex numbers for 30/30 against
    30/30). The score equation still has the bounds as its roots."""
    z = z_value(0.95)

    interval = ratio_interval(*counts, 0.95)

    assert score(interval.lower, *counts) == pytest.approx(z, abs=1e-6)
    assert score(interval.upper, *counts) == pytest.approx(-z, abs=1e-6)
    estimate = (counts[0] / counts[1]) / (counts[2] / counts[3])
    assert interval.lower < estimate < interval.upper


def test_no_event_above_gives_a_lower_bound_of_zero() -> None:
    interval = ratio_interval(0, 40, 5, 100, 0.95)

    assert interval.lower == 0.0
    assert score(interval.upper, 0, 40, 5, 100) == pytest.approx(-z_value(0.95), abs=1e-6)


def test_no_event_below_gives_no_upper_bound() -> None:
    interval = ratio_interval(10, 40, 0, 100, 0.95)

    assert interval.upper == math.inf
    assert interval.lower == pytest.approx(6.651825683, rel=1e-7)


def test_no_event_on_either_side_says_nothing() -> None:
    interval = ratio_interval(0, 30, 0, 30, 0.95)

    assert (interval.lower, interval.upper) == (0.0, math.inf)


def test_the_interval_contains_the_ratio_and_widens_with_confidence() -> None:
    narrow, wide = ratio_interval(12, 30, 25, 400, 0.8), ratio_interval(12, 30, 25, 400, 0.99)

    assert wide.lower < narrow.lower < (12 / 30) / (25 / 400) < narrow.upper < wide.upper


def test_effective_counts_that_are_not_whole_are_accepted() -> None:
    interval = ratio_interval(12, 30, 18.4, 290.7, 0.95)

    assert interval.lower < (12 / 30) / (18.4 / 290.7) < interval.upper


@pytest.mark.parametrize(
    "counts",
    [
        (1, 0, 1, 10),
        (1, 10, 1, 0),
        (-1, 10, 1, 10),
        (11, 10, 1, 10),
        (1, 10, 12, 10),
        (0, 0.5, 0, 0.4),
    ],
    ids=[
        "no-trial-above",
        "no-trial-below",
        "negative",
        "too-many-above",
        "too-many-below",
        "tiny",
    ],
)
def test_counts_that_are_not_two_proportions_are_refused(
    counts: tuple[float, float, float, float],
) -> None:
    with pytest.raises(ValueError, match="ratio"):
        ratio_interval(*counts, 0.95)
