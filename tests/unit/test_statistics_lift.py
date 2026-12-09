"""Lift, precision and the minimum, for one rule version against the random control group."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from portorium.statistics.figures import Missing, NoRandomReference, NotEnough, rate
from portorium.statistics.intervals import wilson
from portorium.statistics.performance import method_for
from portorium.statistics.ratio import mapped_lift_interval, ratio_interval
from portorium.statistics.units import Flag
from tests.statistics_rows import (
    RULE,
    flagged,
    many,
    measure,
    member,
    only,
    short,
    shown,
)


def test_hybrid_lift_is_census_precision_over_the_control_groups_rate() -> None:
    rows = many(flagged, 20, 40) + many(member, 20, 100)

    figures = only(measure(rows)).all

    expected = ratio_interval(20, 40, 20, 100, 0.95)
    lift = shown(figures.lift)
    assert lift.value == pytest.approx(2.5)
    assert (lift.lower, lift.upper) == pytest.approx((expected.lower, expected.upper))
    assert lift.method == "miettinen_nurminen"
    assert [count.name for count in lift.counts] == ["flagged", "control_group"]
    assert shown(figures.precision).value == 0.5
    assert shown(figures.base_rate).value == pytest.approx(0.2)


def test_every_figure_carries_its_interval_counts_and_response_rate() -> None:
    rows = many(flagged, 20, 40) + many(member, 20, 100)

    performance = measure(rows)
    precision = shown(only(performance).all.precision)

    interval = wilson(20, 40, 0.95)
    assert (precision.lower, precision.upper) == pytest.approx((interval.lower, interval.upper))
    (count,) = precision.counts
    assert (count.events, count.n, count.effective_n) == (20, 40, None)
    assert count.response == performance.census_response
    assert count.inconclusive == rate(0, 40, 0.95)
    assert performance.census_response == rate(40, 40, 0.95)
    base = shown(only(performance).all.base_rate)
    assert base.counts[0].effective_n == pytest.approx(100.0)
    assert performance.flagged == 40


def test_a_census_below_the_minimum_of_inspections_says_what_it_misses() -> None:
    rows = many(flagged, 8, 25) + many(member, 20, 100)

    figures = only(measure(rows)).all

    assert figures.precision == NotEnough("wilson", (Missing("flagged", 0, 5),))
    assert short(figures.lift).missing == (Missing("flagged", 0, 5),)
    shown(figures.base_rate)


def test_the_control_group_needs_both_irregularities_and_inspections() -> None:
    rows = many(flagged, 8, 40) + many(member, 4, 100)

    figures = only(measure(rows)).all

    assert short(figures.base_rate).missing == (Missing("control_group", 6, 0),)
    assert short(figures.lift).missing == (Missing("control_group", 6, 0),)
    shown(figures.precision)


def test_figures_are_computed_within_the_control_type_performed() -> None:
    rows = (
        many(flagged, 20, 40, control="physical")
        + many(flagged, 5, 40)
        + many(member, 20, 100)
        + many(member, 12, 30, control="physical")
    )

    by_type = {item.control_type: item.all for item in measure(rows).by_control_type}

    assert sorted(by_type) == ["documentary", "physical"]
    assert shown(by_type["physical"].precision).value == 0.5
    assert by_type["physical"].lift == NoRandomReference("miettinen_nurminen")
    assert shown(by_type["documentary"].lift).value == pytest.approx((5 / 40) / 0.2)


def test_an_inspection_of_a_version_before_the_flag_or_not_performed_is_not_in_the_census() -> None:
    early = [
        replace(row, flags={RULE: Flag(2, "S", "orange", "documentary")})
        for row in many(flagged, 5, 5)
    ]
    not_performed = many(flagged, 0, 3, result="not_performed")
    rows = many(flagged, 20, 40) + early + not_performed + many(member, 20, 100)

    performance = measure(rows)

    precision = shown(only(performance).all.precision)
    assert (precision.counts[0].events, precision.counts[0].n) == (20, 40)
    assert performance.census_response == rate(40, 48, 0.95)


def test_control_group_lift_compares_flagged_random_checks_with_all_of_them() -> None:
    """30 flagged members, 15 irregular; 90 others, 9 irregular. p_F = 0.5, p = 24/120 = 0.2,
    lift 2.5. The interval maps the ratio p_F / p_U = 0.5 / 0.1 through RR / (s RR + 1 - s),
    over Wilson's interval for s = 30/120."""
    rows = many(member, 15, 30, rule=True) + many(member, 9, 90)

    figures = only(measure(rows, "control_group")).all

    expected = mapped_lift_interval((15, 30), (9, 90), (30, 120), 0.95)
    lift, precision = shown(figures.lift), shown(figures.precision)
    assert lift.counts[0].inconclusive == rate(0, 30, 0.95)
    assert lift.value == pytest.approx(2.5)
    assert (lift.lower, lift.upper) == pytest.approx((expected.lower, expected.upper))
    assert lift.method == "miettinen_nurminen_unflagged"
    assert precision.value == pytest.approx(0.5)
    assert precision.counts[0].name == "flagged_control_group"


def test_the_mapped_interval_takes_the_extremes_over_the_share_flagged() -> None:
    relative = ratio_interval(15, 30, 9, 90, 0.95)
    shares = wilson(30, 120, 0.95)

    interval = mapped_lift_interval((15, 30), (9, 90), (30, 120), 0.95)

    def mapped(ratio: float, part: float) -> float:
        return ratio / (part * ratio + 1 - part)

    assert interval.lower == pytest.approx(mapped(relative.lower, shares.upper))
    assert interval.upper == pytest.approx(mapped(relative.upper, shares.lower))
    assert interval.upper > mapped(relative.upper, 0.25)


def test_a_rule_that_flags_every_irregular_random_check_is_bounded_by_one_over_its_share() -> None:
    rows = many(member, 12, 30, rule=True) + many(member, 0, 90)

    lift = shown(only(measure(rows, "control_group")).all.lift)

    assert lift.value == pytest.approx(4.0)
    assert lift.upper == pytest.approx(1 / wilson(30, 120, 0.95).lower)
    assert lift.lower < 4.0


def test_a_rule_that_flags_every_random_check_is_bounded_by_its_rate_and_its_share() -> None:
    """With no unflagged random check, their rate is anything up to 1, so the lift is at least
    p_F / (s p_F + 1 - s) at the lowest p_F and s, and at most 1 / s at the lowest s."""
    rows = many(member, 12, 40, rule=True)

    lift = shown(only(measure(rows, "control_group")).all.lift)

    rate_low, share_low = wilson(12, 40, 0.95).lower, wilson(40, 40, 0.95).lower
    assert lift.value == 1.0
    assert lift.lower == pytest.approx(rate_low / (share_low * rate_low + 1 - share_low))
    assert lift.upper == pytest.approx(1 / share_low)


def test_the_reviews_example_of_a_group_all_flagged_has_a_lower_bound_of_0_806() -> None:
    interval = mapped_lift_interval((20, 100), None, (100, 100), 0.95)

    assert interval.lower == pytest.approx(0.8062, abs=1e-4)


def test_the_control_group_method_has_no_census() -> None:
    rows = many(flagged, 20, 40) + many(member, 20, 100)

    performance = measure(rows, "control_group")

    assert performance.census_response is None
    assert [item.control_type for item in performance.by_control_type] == ["documentary"]


@pytest.mark.parametrize(
    ("channel", "defaults", "method"),
    [
        ("orange", {"green"}, "hybrid"),
        ("green", {"green"}, "control_group"),
        ("green", set(), "hybrid"),
        ("green", {"green", "white"}, "control_group"),
    ],
)
def test_a_rule_that_recommends_the_default_channel_is_measured_on_the_control_group(
    channel: str, defaults: set[str], method: str
) -> None:
    assert method_for(channel, defaults) == method


def test_lift_bounds_are_finite_whenever_shown() -> None:
    rows = many(flagged, 30, 30) + many(member, 10, 300)

    lift = shown(only(measure(rows)).all.lift)

    assert math.isfinite(lift.upper)
    assert lift.lower < 30.0 < lift.upper
