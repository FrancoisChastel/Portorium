"""How often the lift intervals hold the true lift: seeded replications of the pure functions.

The single-seed API scenario checks the plumbing; these check the statistics. Each configuration
draws a control group (or a population with its census) many times with a fixed seed, keeps the
replications that meet the minimum, and counts how often the 95% interval holds the true value.
The configurations are those of the independent reviews (``coverage_probe.py``, ``coverage2.py``,
``probe2.py``), including a half-flagged group with a strong ratio, where treating the share
flagged as known covered only 55 to 80% of the time, a rule with no lift at all and a rule that
flags 3%. A weighted case goes through ``flag_performance`` itself, so that Kish's effective counts
are covered too.
"""

from __future__ import annotations

import random

import pytest

from portorium.statistics.figures import Shown
from portorium.statistics.observed import draw
from portorium.statistics.performance import Method, flag_performance
from portorium.statistics.ratio import mapped_lift_interval, ratio_interval
from portorium.statistics.units import Decided, DeclarationRow, Flag, FlagKey, Member, Report
from tests.statistics_rows import CONFIG, EVERYWHERE, RULE, RULE_SET

REPLICATIONS = 2000
MINIMUM_COVERAGE = 0.95
MINIMUM_AT_THE_EDGES = 0.94
"""For a lift of exactly 1, where the interval is least conservative, and for the weighted
lifts."""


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
        (1500, 0.03, 0.4, 0.05),
    ],
)
def test_the_control_group_lift_interval_holds_the_truth_at_least_95_percent_of_the_time(
    n: int, share: float, flagged_rate: float, other_rate: float
) -> None:
    assert _control_group_coverage(n, share, flagged_rate, other_rate) >= MINIMUM_COVERAGE


def test_the_control_group_lift_interval_holds_at_a_lift_of_one() -> None:
    """Where the interval is least conservative: 94.6% at 95%."""
    assert _control_group_coverage(300, 0.5, 0.1, 0.1) >= MINIMUM_AT_THE_EDGES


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


SEGMENTS = {"A": (0.1, 0.3, 0.4, 0.05), "B": (0.4, 0.6, 0.2, 0.02)}
"""Segment: (sampling rate, share flagged, flagged rate, unflagged rate). The segments have 400
declarations each, so A's random checks weigh four times B's."""
PER_SEGMENT = 400


def _weighted_truth() -> float:
    flagged = sum(share for _, share, _, _ in SEGMENTS.values())
    found_flagged = sum(share * rate for _, share, rate, _ in SEGMENTS.values())
    found = sum(share * rate + (1 - share) * other for _, share, rate, other in SEGMENTS.values())
    return (found_flagged / flagged) / (found / len(SEGMENTS))


def _segment_rows(
    draws: random.Random, segment: str
) -> tuple[list[DeclarationRow], list[DeclarationRow]]:
    """One draw of a segment: its random checks, and every flagged declaration (the census)."""
    rate, share, flagged_rate, other_rate = SEGMENTS[segment]
    flag: dict[FlagKey, Flag] = {RULE: Flag(1, segment, "orange", "documentary")}
    member = Member(
        1, segment, rate, "orange", "documentary", "documentary", (Decided(1, RULE_SET, 1),)
    )
    drawn, census = [], []
    for number in range(PER_SEGMENT):
        flagged, chosen = draws.random() < share, draws.random() < rate
        found = draws.random() < (flagged_rate if flagged else other_rate)
        if not (flagged or chosen):
            continue
        report = Report(1, "irregularity" if found else "compliant", "documentary", found)
        row = DeclarationRow(
            f"{segment}-{number}", member if chosen else None, flag if flagged else {}, report
        )
        if chosen:
            drawn.append(row)
        if flagged:
            census.append(row)
    return drawn, census


def _weighted_coverage() -> dict[Method, float]:
    """Both lifts from the same replications: each draws the two segments once."""
    draws = random.Random(20261211)  # noqa: S311 - a reproducible simulation
    truth = _weighted_truth()
    methods: tuple[Method, ...] = ("hybrid", "control_group")
    held = dict.fromkeys(methods, 0)
    used = dict.fromkeys(methods, 0)
    for _ in range(REPLICATIONS):
        drawn, census = [], []
        for segment in SEGMENTS:
            members, flagged = _segment_rows(draws, segment)
            drawn += members
            census += flagged
        weighed = draw(drawn, None, CONFIG)
        for method in methods:
            performance = flag_performance(census, weighed, RULE, method, EVERYWHERE, None, CONFIG)
            lift = performance.by_control_type[0].all.lift
            if isinstance(lift, Shown):
                used[method] += 1
                held[method] += lift.lower <= truth <= lift.upper
    assert min(used.values()) > REPLICATIONS * 0.8
    return {method: held[method] / used[method] for method in methods}


def test_weighted_lift_intervals_hold_the_truth_through_kish_counts() -> None:
    coverage = _weighted_coverage()

    assert coverage["hybrid"] >= MINIMUM_AT_THE_EDGES
    assert coverage["control_group"] >= MINIMUM_AT_THE_EDGES


def _kish(weights: list[float]) -> float:
    return sum(weights) ** 2 / sum(weight * weight for weight in weights)


def _weighted_share(rows: list[DeclarationRow]) -> tuple[float, float]:
    """``(share irregular, Kish's n)`` of random checks that all responded, weighted by 1/rate."""
    weights = [1 / row.member.rate for row in rows if row.member is not None]
    found = sum(
        weight
        for row, weight in zip(rows, weights, strict=True)
        if row.report is not None and row.report.irregular
    )
    return found / sum(weights), _kish(weights)


def test_weighted_lift_intervals_rest_on_kish_effective_counts() -> None:
    """One weighted draw, computed independently: both intervals use Kish's effective sample
    sizes, not the raw counts of random checks."""
    draws = random.Random(20261212)  # noqa: S311 - a reproducible simulation
    drawn, census = [], []
    for segment in SEGMENTS:
        members, flagged = _segment_rows(draws, segment)
        drawn += members
        census += flagged
    weighed = draw(drawn, None, CONFIG)

    hybrid = flag_performance(census, weighed, RULE, "hybrid", EVERYWHERE, None, CONFIG)
    group = flag_performance(census, weighed, RULE, "control_group", EVERYWHERE, None, CONFIG)

    base, base_n = _weighted_share(drawn)
    found = sum(1 for row in census if row.report is not None and row.report.irregular)
    expected = ratio_interval(found, len(census), base * base_n, base_n, 0.95)
    lift = hybrid.by_control_type[0].all.lift
    assert isinstance(lift, Shown)
    assert (lift.lower, lift.upper) == pytest.approx((expected.lower, expected.upper))
    flagged = [row for row in drawn if RULE in row.flags]
    others = [row for row in drawn if RULE not in row.flags]
    weights = [1 / row.member.rate for row in drawn if row.member is not None]
    share = sum(1 / row.member.rate for row in flagged if row.member is not None) / sum(weights)
    (rate_f, n_f), (rate_u, n_u) = _weighted_share(flagged), _weighted_share(others)
    expected = mapped_lift_interval(
        (rate_f * n_f, n_f), (rate_u * n_u, n_u), (share * _kish(weights), _kish(weights)), 0.95
    )
    lift = group.by_control_type[0].all.lift
    assert isinstance(lift, Shown)
    assert (lift.lower, lift.upper) == pytest.approx((expected.lower, expected.upper))
    assert _kish(weights) < len(drawn) * 0.9
