"""How often the lift intervals hold the true lift: seeded replications of the pure functions.

The single-seed API scenario checks the plumbing; these check the statistics. Each configuration
draws a control group (or a population with its census) many times with a fixed seed, keeps the
replications that meet the minimum, and counts how often the 95% interval holds the true value.
The configurations are those of the independent review (``coverage_probe.py``, ``coverage2.py``),
including a half-flagged group with a strong ratio, where treating the share flagged as known
covered only 55 to 80% of the time.
"""

from __future__ import annotations

import random

import pytest

from portorium.statistics.ratio import mapped_lift_interval, ratio_interval

REPLICATIONS = 2000
MINIMUM_COVERAGE = 0.93


def _control_group_coverage(n: int, share: float, flagged_rate: float, other_rate: float) -> float:
    draws = random.Random(20261209)  # noqa: S311 - a reproducible simulation
    truth = flagged_rate / (share * flagged_rate + (1 - share) * other_rate)
    held = used = 0
    for _ in range(REPLICATIONS):
        flagged_n = draws.binomialvariate(n, share)
        other_n = n - flagged_n
        flagged_events = draws.binomialvariate(flagged_n, flagged_rate)
        other_events = draws.binomialvariate(other_n, other_rate)
        if flagged_n < 30 or flagged_events + other_events < 10:
            continue
        used += 1
        others = (other_events, other_n) if other_n else None
        interval = mapped_lift_interval((flagged_events, flagged_n), others, (flagged_n, n), 0.95)
        held += interval.lower <= truth <= interval.upper
    assert used > REPLICATIONS * 0.8
    return held / used


@pytest.mark.parametrize(
    ("n", "share", "flagged_rate", "other_rate"),
    [
        (600, 0.1, 0.3, 0.05),
        (600, 0.3, 0.3, 0.05),
        (400, 0.5, 0.4, 0.05),
        (300, 0.7, 0.3, 0.03),
        (2000, 0.5, 0.5, 0.02),
        (1000, 0.8, 0.25, 0.01),
        (1000, 0.6, 0.04, 0.12),
    ],
)
def test_the_control_group_lift_interval_holds_the_truth_at_least_93_percent_of_the_time(
    n: int, share: float, flagged_rate: float, other_rate: float
) -> None:
    assert _control_group_coverage(n, share, flagged_rate, other_rate) >= MINIMUM_COVERAGE


def _hybrid_coverage(
    population: int, drawn_rate: float, flagged_share: float, flagged_rate: float, other_rate: float
) -> float:
    """The census is every flagged declaration; the control group is a random draw that shares
    the flagged random checks with it."""
    draws = random.Random(20261210)  # noqa: S311 - a reproducible simulation
    truth = flagged_rate / (flagged_share * flagged_rate + (1 - flagged_share) * other_rate)
    held = used = 0
    for _ in range(REPLICATIONS // 2):
        census = [0, 0]
        group = [0, 0]
        for _ in range(population):
            flagged = draws.random() < flagged_share
            found = draws.random() < (flagged_rate if flagged else other_rate)
            if flagged:
                census = [census[0] + found, census[1] + 1]
            if draws.random() < drawn_rate:
                group = [group[0] + found, group[1] + 1]
        if census[1] < 30 or group[0] < 10 or group[1] < 30:
            continue
        used += 1
        interval = ratio_interval(census[0], census[1], group[0], group[1], 0.95)
        held += interval.lower <= truth <= interval.upper
    return held / used


@pytest.mark.parametrize(
    ("population", "drawn_rate", "flagged_share", "flagged_rate", "other_rate"),
    [(2000, 0.1, 0.05, 0.3, 0.05), (2000, 0.1, 0.5, 0.3, 0.05), (1500, 0.3, 0.6, 0.3, 0.02)],
)
def test_the_hybrid_lift_interval_holds_the_truth_although_the_groups_overlap(
    population: int, drawn_rate: float, flagged_share: float, flagged_rate: float, other_rate: float
) -> None:
    coverage = _hybrid_coverage(population, drawn_rate, flagged_share, flagged_rate, other_rate)

    assert coverage >= MINIMUM_COVERAGE
