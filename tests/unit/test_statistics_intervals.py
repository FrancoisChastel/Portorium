"""Intervals for proportions: Wilson's score interval, Kish's effective sample size and
Newcombe's interval for a difference of two independent proportions.

The published values come from R. G. Newcombe, "Two-sided confidence intervals for the single
proportion: comparison of seven methods", Statistics in Medicine 17 (1998) 857-872, Table II
(Wilson's score method, 95%), and "Interval estimation for the difference between independent
proportions: comparison of eleven methods", Statistics in Medicine 17 (1998) 873-890, Table II
(method 10, the hybrid score interval, 95%).
"""

from __future__ import annotations

import math

import pytest
from statsmodels.stats.proportion import confint_proportions_2indep, proportion_confint

from portorium.statistics.intervals import (
    effective_size,
    newcombe_difference,
    weighted_share,
    wilson,
    z_value,
)


@pytest.mark.parametrize(
    ("events", "n", "lower", "upper"),
    [
        (81, 263, 0.2553, 0.3662),
        (15, 148, 0.0624, 0.1605),
        (0, 20, 0.0, 0.1611),
        (1, 29, 0.0061, 0.1718),
    ],
    ids=["81-of-263", "15-of-148", "none-of-20", "one-of-29"],
)
def test_wilson_gives_newcombes_published_intervals(
    events: int, n: int, lower: float, upper: float
) -> None:
    interval = wilson(events, n, 0.95)

    assert (round(interval.lower, 4), round(interval.upper, 4)) == (lower, upper)


@pytest.mark.parametrize(
    ("events", "n", "confidence"),
    [(0, 1, 0.95), (1, 1, 0.95), (0, 30, 0.8), (30, 30, 0.99), (7, 50, 0.9), (499, 1000, 0.95)],
)
def test_wilson_matches_statsmodels(events: int, n: int, confidence: float) -> None:
    expected = proportion_confint(events, n, alpha=1 - confidence, method="wilson")

    interval = wilson(events, n, confidence)

    assert (interval.lower, interval.upper) == pytest.approx(expected, abs=1e-12)


def test_wilson_is_defined_at_zero_and_at_every_event() -> None:
    none, every = wilson(0, 30, 0.95), wilson(30, 30, 0.95)

    assert none.lower == 0.0
    assert 0.0 < none.upper < 0.2
    assert every.upper == 1.0
    assert every.lower == pytest.approx(1 - none.upper)


def test_wilson_accepts_an_effective_sample_size_that_is_not_whole() -> None:
    interval = wilson(12.5, 41.7, 0.95)

    assert interval.lower < 12.5 / 41.7 < interval.upper


@pytest.mark.parametrize(("events", "n"), [(0, 0), (-1, 10), (11, 10), (1, -5)])
def test_wilson_refuses_counts_that_are_not_a_proportion(events: float, n: float) -> None:
    with pytest.raises(ValueError, match="Wilson"):
        wilson(events, n, 0.95)


@pytest.mark.parametrize("confidence", [0.0, 1.0, -0.1, 1.5])
def test_confidence_must_be_strictly_between_zero_and_one(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence"):
        z_value(confidence)


def test_z_value_is_the_two_sided_normal_quantile() -> None:
    assert z_value(0.95) == pytest.approx(1.959963984540054)
    assert z_value(0.80) == pytest.approx(1.2815515655446004)


@pytest.mark.parametrize(
    ("weights", "expected"),
    [([1.0, 1.0, 1.0, 1.0], 4.0), ([2.0, 2.0], 2.0), ([1.0, 3.0], 1.6), ([5.0], 1.0), ([], 0.0)],
    ids=["equal", "equal-not-one", "unequal", "single", "empty"],
)
def test_effective_size_is_kishs_formula(weights: list[float], expected: float) -> None:
    """Kish: (sum w)^2 / sum w^2. For weights 1 and 3: 16 / 10 = 1.6."""
    assert effective_size(weights) == pytest.approx(expected)


def test_weighted_share_with_equal_weights_is_the_plain_share() -> None:
    share = weighted_share([(2.0, True), (2.0, False), (2.0, False), (2.0, True)])

    assert (share.value, share.effective_n, share.events, share.n) == (0.5, 4.0, 2, 4)


def test_weighted_share_counts_each_observation_by_its_weight() -> None:
    """One irregular declaration standing for 9, one clean one standing for 1: 9 / 10."""
    share = weighted_share([(9.0, True), (1.0, False)])

    assert share.value == pytest.approx(0.9)
    assert share.effective_n == pytest.approx(100 / 82)
    assert (share.events, share.n) == (1, 2)


def test_weighted_share_of_nothing_is_undefined() -> None:
    with pytest.raises(ValueError, match="observation"):
        weighted_share([])


@pytest.mark.parametrize(
    ("first", "second", "lower", "upper"),
    [((56, 70), (48, 80), 0.0524, 0.3339), ((9, 10), (3, 10), 0.1705, 0.8090)],
    ids=["56-of-70-and-48-of-80", "9-of-10-and-3-of-10"],
)
def test_newcombe_gives_his_published_intervals(
    first: tuple[int, int], second: tuple[int, int], lower: float, upper: float
) -> None:
    difference = newcombe_difference(*first, *second, 0.95)

    assert (round(difference.lower, 4), round(difference.upper, 4)) == (lower, upper)


@pytest.mark.parametrize(
    "counts",
    [(10, 40, 5, 100), (0, 40, 5, 100), (40, 40, 0, 100), (0, 30, 30, 30), (3, 31, 3, 31)],
    ids=["ordinary", "zero-on-the-left", "all-and-none", "none-and-all", "equal"],
)
def test_newcombe_matches_statsmodels(counts: tuple[int, int, int, int]) -> None:
    expected = confint_proportions_2indep(*counts, compare="diff", method="newcomb")

    difference = newcombe_difference(*counts, 0.95)

    assert (difference.lower, difference.upper) == pytest.approx(expected, abs=1e-12)
    assert difference.value == pytest.approx(counts[0] / counts[1] - counts[2] / counts[3])


def test_newcombe_stays_within_minus_one_and_one() -> None:
    difference = newcombe_difference(30, 30, 0, 30, 0.99)

    assert -1.0 <= difference.lower <= difference.upper <= 1.0
    assert not math.isnan(difference.lower)
