"""Welch's interval for a difference of two means, with Student's t quantile computed in pure
Python and checked against SciPy and statsmodels."""

from __future__ import annotations

import pytest
from scipy import stats
from statsmodels.stats.weightstats import CompareMeans, DescrStatsW

from portorium.statistics.means import summarise, t_quantile, welch_difference


@pytest.mark.parametrize("degrees", [1, 2, 3, 5, 9.5, 29, 30, 120, 10_000])
@pytest.mark.parametrize("probability", [0.9, 0.95, 0.975, 0.995])
def test_t_quantile_matches_scipy(degrees: float, probability: float) -> None:
    assert t_quantile(probability, degrees) == pytest.approx(
        float(stats.t.ppf(probability, degrees)), rel=1e-9
    )


def test_t_quantile_of_one_half_is_zero() -> None:
    assert t_quantile(0.5, 7) == 0.0


@pytest.mark.parametrize(("probability", "degrees"), [(0.4, 5), (1.0, 5), (0.9, 0), (0.9, -1)])
def test_t_quantile_refuses_what_it_does_not_compute(probability: float, degrees: float) -> None:
    with pytest.raises(ValueError, match="quantile"):
        t_quantile(probability, degrees)


def test_summarise_gives_the_count_mean_and_sample_variance() -> None:
    sample = summarise([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0])

    assert (sample.n, sample.mean) == (8, 5.0)
    assert sample.variance == pytest.approx(32 / 7)


WAITS_RANDOM = [3600.0, 7200.0, 900.0, 15000.0, 4000.0, 3000.0, 8000.0, 12000.0, 500.0, 6000.0]
WAITS_TARGETED = [1800.0, 2400.0, 3000.0, 600.0, 1200.0, 900.0, 2000.0, 2500.0]


@pytest.mark.parametrize("confidence", [0.8, 0.95, 0.99])
def test_welch_matches_statsmodels(confidence: float) -> None:
    compared = CompareMeans(DescrStatsW(WAITS_RANDOM), DescrStatsW(WAITS_TARGETED))
    expected = compared.tconfint_diff(alpha=1 - confidence, usevar="unequal")

    difference = welch_difference(summarise(WAITS_RANDOM), summarise(WAITS_TARGETED), confidence)

    assert (difference.lower, difference.upper) == pytest.approx(expected, rel=1e-9)
    assert difference.value == pytest.approx(sum(WAITS_RANDOM) / 10 - sum(WAITS_TARGETED) / 8)


def test_two_samples_without_spread_give_the_difference_itself() -> None:
    difference = welch_difference(summarise([1.0, 1.0, 1.0]), summarise([0.5, 0.5]), 0.95)

    assert (difference.value, difference.lower, difference.upper) == (0.5, 0.5, 0.5)


def test_one_sample_without_spread_uses_the_other_ones_degrees_of_freedom() -> None:
    constant, spread = summarise([1.0, 1.0, 1.0, 1.0]), summarise([0.0, 1.0, 0.0, 1.0, 1.0])
    half_width = t_quantile(0.975, 4) * (spread.variance / 5) ** 0.5

    difference = welch_difference(constant, spread, 0.95)

    assert difference.upper - difference.value == pytest.approx(half_width)


def test_a_mean_needs_two_values_to_have_a_spread() -> None:
    with pytest.raises(ValueError, match="two"):
        welch_difference(summarise([1.0]), summarise([1.0, 2.0]), 0.95)
