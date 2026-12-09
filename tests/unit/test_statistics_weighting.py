"""Weights, recall, material irregularities and segments, and the documentation's worked
example."""

from __future__ import annotations

from dataclasses import replace

import pytest

from portorium.statistics.figures import rate
from portorium.statistics.units import DeclarationRow
from tests.statistics_rows import (
    OTHER,
    UNWEIGHTED,
    flagged,
    many,
    measure,
    member,
    only,
    short,
    shown,
)


def test_members_without_a_response_raise_their_segments_weights() -> None:
    """Segment A, rate 0.1: 50 members, 40 responded, 4 irregular, so each respondent weighs
    1/0.1 * 50/40 = 12.5. Segment B, rate 0.5: 40 members, all responded, 20 irregular, weight 2.
    Base rate = (4*12.5 + 20*2) / (40*12.5 + 40*2) = 90 / 580."""
    rows = (
        many(member, 4, 40, segment="A", rate=0.1)
        + many(member, 0, 10, segment="A", rate=0.1, responded=False)
        + many(member, 20, 40, segment="B", rate=0.5)
    )

    performance = measure(rows)
    base = shown(only(performance).all.base_rate)

    assert base.value == pytest.approx(90 / 580)
    weights = [12.5] * 40 + [2.0] * 40
    kish = sum(weights) ** 2 / sum(weight * weight for weight in weights)
    assert base.counts[0].effective_n == pytest.approx(kish)
    assert performance.control_group_response == rate(80, 90, 0.95)


def test_unweighted_pools_the_respondents() -> None:
    rows = many(member, 4, 40, segment="A", rate=0.1) + many(member, 20, 40, segment="B", rate=0.5)

    base = shown(only(measure(rows, config=UNWEIGHTED)).all.base_rate)

    assert base.value == pytest.approx(24 / 80)
    assert base.counts[0].effective_n is None


def test_a_segment_with_no_respondent_is_left_out_and_named() -> None:
    rows = many(member, 20, 100, segment="A") + many(member, 0, 7, segment="B", responded=False)

    performance = measure(rows)

    assert performance.unrepresented == ("B",)
    assert shown(only(performance).all.base_rate).value == pytest.approx(0.2)


def test_a_single_segment_with_one_rate_weighs_like_no_weighting() -> None:
    rows = many(flagged, 15, 30) + many(member, 12, 60, rate=0.05)

    weighted = shown(only(measure(rows)).all.lift)
    plain = shown(only(measure(rows, config=UNWEIGHTED)).all.lift)

    assert weighted.value == pytest.approx(plain.value)
    assert (weighted.lower, weighted.upper) == pytest.approx((plain.lower, plain.upper))


def test_recall_is_the_weighted_share_of_irregular_random_checks_the_rule_flagged() -> None:
    rows = many(member, 8, 10, rule=True) + many(member, 12, 90) + many(flagged, 15, 30)

    recall = shown(only(measure(rows)).all.recall)

    assert recall.value == pytest.approx(8 / 20)
    assert (recall.counts[0].events, recall.counts[0].n) == (8, 20)
    assert recall.counts[0].name == "irregular_control_group"


def test_material_figures_count_only_infractions_of_medium_or_high_severity() -> None:
    rows = (
        many(flagged, 12, 30)
        + many(flagged, 10, 10, material=False)
        + many(member, 10, 60)
        + many(member, 10, 10, material=False)
    )

    by_type = only(measure(rows))

    assert shown(by_type.all.precision).value == pytest.approx(22 / 40)
    assert shown(by_type.material_irregularity.precision).value == pytest.approx(12 / 40)
    assert shown(by_type.material_irregularity.lift).value == pytest.approx((12 / 40) / (10 / 70))


def test_a_segment_keeps_the_census_flagged_there_and_the_members_drawn_there() -> None:
    rows = (
        many(flagged, 15, 30, segment="A")
        + many(flagged, 2, 30, segment="B")
        + many(member, 10, 50, segment="A")
        + many(member, 30, 50, segment="B")
    )

    performance = measure(rows, segment="A")

    figures = only(performance).all
    assert shown(figures.precision).value == 0.5
    assert shown(figures.base_rate).value == pytest.approx(0.2)
    assert performance.flagged == 30
    assert performance.control_group_response.n == 50


def test_another_rules_flags_do_not_count() -> None:
    rows = many(flagged, 20, 40, key=OTHER) + many(member, 20, 100)

    performance = measure(rows)

    assert performance.flagged == 0
    assert short(only(performance).all.precision).missing[0].inspections == 30


def test_with_no_data_there_is_no_control_type_and_no_rate() -> None:
    performance = measure([])

    assert performance.by_control_type == ()
    assert performance.control_group_response.value is None
    assert performance.census_response is not None
    assert performance.census_response.value is None


def _segment(
    name: str, rate_of: float, irregular: int, responded: int, members: int, hit: int
) -> list[DeclarationRow]:
    found = [
        member(number, number < irregular, segment=name, rate=rate_of, rule=number < hit)
        for number in range(responded)
    ]
    absent = many(member, 0, members - responded, segment=name, rate=rate_of, responded=False)
    return found + [replace(row, declaration_id=row.declaration_id + "-x") for row in absent]


def test_the_worked_example_of_the_documentation() -> None:
    """``docs/statistics.md``, "A worked example": 400 flagged, 380 with a report, 120 irregular,
    of which 31 are random checks; segment A at 5%, 27 irregular of 270 respondents out of 300
    members, 9 of them flagged; segment B at 20%, 38 of 190 out of 200, 22 flagged."""
    rows = (
        many(flagged, 120 - 31, 380 - 31)
        + [
            replace(row, report=None, declaration_id=f"F-none-{n}")
            for n, row in enumerate(many(flagged, 0, 20))
        ]
        + _segment("A", 0.05, 27, 270, 300, 9)
        + _segment("B", 0.2, 38, 190, 200, 22)
    )

    figures = only(measure(rows)).all

    lift, base, recall = shown(figures.lift), shown(figures.base_rate), shown(figures.recall)
    precision = shown(figures.precision)
    assert (precision.counts[0].events, precision.counts[0].n) == (120, 380)
    assert (precision.value, precision.lower, precision.upper) == pytest.approx(
        (0.316, 0.271, 0.364), abs=5e-4
    )
    assert (base.value, base.lower, base.upper) == pytest.approx((0.114, 0.085, 0.152), abs=5e-4)
    assert base.counts[0].effective_n == pytest.approx(353.5, abs=0.05)
    assert (lift.value, lift.lower, lift.upper) == pytest.approx((2.76, 2.00, 3.83), abs=5e-3)
    assert (recall.value, recall.lower, recall.upper) == pytest.approx(
        (0.395, 0.265, 0.541), abs=5e-4
    )
