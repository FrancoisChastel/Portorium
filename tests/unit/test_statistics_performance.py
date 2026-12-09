"""The figures of one rule version or signal threshold against the random control group.

Rows are built by hand: ``flagged`` makes a declaration the rule flagged and that was inspected
outside the control group, ``member`` a random check.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from portorium.statistics.figures import (
    Config,
    Figure,
    Minimum,
    Missing,
    NotEnough,
    Rate,
    Shown,
    rate,
)
from portorium.statistics.intervals import wilson
from portorium.statistics.performance import (
    ControlTypeFigures,
    FlagPerformance,
    Method,
    flag_performance,
    method_for,
)
from portorium.statistics.ratio import ratio_interval
from portorium.statistics.units import DeclarationRow, Flag, FlagKey, Member, Report, RuleKey

RULE = RuleKey("R-1", 1)
OTHER = RuleKey("R-2", 1)
CONFIG = Config(weighting="inverse_rate", confidence=0.95, minimum=Minimum(10, 30))
UNWEIGHTED = replace(CONFIG, weighting="unweighted")


def _report(
    irregular: bool,
    control: str = "documentary",
    result: str | None = None,
    material: bool | None = None,
) -> Report:
    return Report(
        version=1,
        result=result or ("irregularity" if irregular else "compliant"),
        control_performed=control,
        material=irregular if material is None else material,
    )


def flagged(
    number: int, irregular: bool, *, segment: str = "S", key: RuleKey = RULE, **report: Any
) -> DeclarationRow:
    flag = Flag(version=1, segment=segment, channel="orange", control_type="documentary")
    return DeclarationRow(f"F-{number}", flags={key: flag}, report=_report(irregular, **report))


def member(
    number: int,
    irregular: bool,
    *,
    segment: str = "S",
    rate: float = 0.1,
    responded: bool = True,
    rule: bool = False,
    **report: Any,
) -> DeclarationRow:
    drawn = Member(1, segment, rate, "orange", "documentary", responded)
    flags: dict[FlagKey, Flag] = {RULE: Flag(1, segment, "orange", "documentary")} if rule else {}
    outcome = _report(irregular, **report) if responded else None
    return DeclarationRow(f"M-{segment}-{number}", member=drawn, flags=flags, report=outcome)


def _many(
    make: Callable[..., DeclarationRow], irregular: int, total: int, **options: Any
) -> list[DeclarationRow]:
    return [make(number, number < irregular, **options) for number in range(total)]


def _only(performance: FlagPerformance) -> ControlTypeFigures:
    (single,) = performance.by_control_type
    return single


def _shown(figure: Figure) -> Shown:
    assert isinstance(figure, Shown), figure
    return figure


def _rate(events: int, n: int) -> Rate:
    return rate(events, n, 0.95)


def _short(figure: Figure) -> NotEnough:
    assert isinstance(figure, NotEnough), figure
    return figure


def _measure(
    rows: list[DeclarationRow],
    method: Method = "hybrid",
    segment: str | None = None,
    config: Config = CONFIG,
) -> FlagPerformance:
    return flag_performance(rows, RULE, method, segment, config)


def test_hybrid_lift_is_census_precision_over_the_control_groups_rate() -> None:
    rows = _many(flagged, 20, 40) + _many(member, 20, 100)

    figures = _only(_measure(rows)).all

    expected = ratio_interval(20, 40, 20, 100, 0.95)
    lift = _shown(figures.lift)
    assert lift.value == pytest.approx(2.5)
    assert (lift.lower, lift.upper) == pytest.approx((expected.lower, expected.upper))
    assert lift.method == "miettinen_nurminen"
    assert [count.name for count in lift.counts] == ["flagged", "control_group"]
    assert _shown(figures.precision).value == 0.5
    assert _shown(figures.base_rate).value == pytest.approx(0.2)


def test_every_figure_carries_its_interval_counts_and_response_rate() -> None:
    rows = _many(flagged, 20, 40) + _many(member, 20, 100)

    performance = _measure(rows)
    precision = _shown(_only(performance).all.precision)

    interval = wilson(20, 40, 0.95)
    assert (precision.lower, precision.upper) == pytest.approx((interval.lower, interval.upper))
    (count,) = precision.counts
    assert (count.events, count.n, count.effective_n) == (20, 40, None)
    assert count.response == performance.census_response
    assert performance.census_response == _rate(40, 40)
    base = _shown(_only(performance).all.base_rate)
    assert base.counts[0].effective_n == pytest.approx(100.0)
    assert performance.flagged == 40


def test_below_the_minimum_the_answer_is_what_is_missing() -> None:
    rows = _many(flagged, 8, 25) + _many(member, 20, 100)

    figures = _only(_measure(rows)).all

    assert figures.precision == NotEnough("wilson", (Missing("flagged", 2, 5),))
    assert _short(figures.lift).missing == (Missing("flagged", 2, 5),)
    assert isinstance(figures.base_rate, Shown)


def test_figures_are_computed_within_the_control_type_performed() -> None:
    rows = (
        _many(flagged, 20, 40, control="physical")
        + _many(flagged, 5, 40)
        + _many(member, 20, 100)
        + _many(member, 12, 30, control="physical", segment="S")
    )

    performance = _measure(rows)

    by_type = {item.control_type: item.all for item in performance.by_control_type}
    assert sorted(by_type) == ["documentary", "physical"]
    assert _shown(by_type["physical"].lift).value == pytest.approx(0.5 / 0.4)
    assert isinstance(by_type["documentary"].lift, NotEnough)


def test_an_inspection_of_a_version_before_the_flag_or_not_performed_is_not_in_the_census() -> None:
    early = [
        replace(row, flags={RULE: Flag(2, "S", "orange", "documentary")})
        for row in _many(flagged, 5, 5)
    ]
    not_performed = _many(flagged, 0, 3, result="not_performed")
    rows = _many(flagged, 20, 40) + early + not_performed + _many(member, 20, 100)

    performance = _measure(rows)

    precision = _shown(_only(performance).all.precision)
    assert (precision.counts[0].events, precision.counts[0].n) == (20, 40)
    assert performance.census_response == _rate(40, 48)


def test_members_without_a_response_raise_their_segments_weights() -> None:
    """Segment A, rate 0.1: 50 members, 40 responded, 4 irregular, so each respondent weighs
    1/0.1 * 50/40 = 12.5. Segment B, rate 0.5: 40 members, all responded, 20 irregular, weight 2.
    Base rate = (4*12.5 + 20*2) / (40*12.5 + 40*2) = 90 / 580."""
    rows = (
        _many(member, 4, 40, segment="A", rate=0.1)
        + _many(member, 0, 10, segment="A", rate=0.1, responded=False)
        + _many(member, 20, 40, segment="B", rate=0.5)
    )

    performance = _measure(rows)
    base = _shown(_only(performance).all.base_rate)

    assert base.value == pytest.approx(90 / 580)
    weights = [12.5] * 40 + [2.0] * 40
    kish = sum(weights) ** 2 / sum(weight * weight for weight in weights)
    assert base.counts[0].effective_n == pytest.approx(kish)
    assert performance.control_group_response == _rate(80, 90)


def test_unweighted_pools_the_respondents() -> None:
    rows = _many(member, 4, 40, segment="A", rate=0.1) + _many(
        member, 20, 40, segment="B", rate=0.5
    )

    base = _shown(_only(_measure(rows, config=UNWEIGHTED)).all.base_rate)

    assert base.value == pytest.approx(24 / 80)
    assert base.counts[0].effective_n is None


def test_a_segment_with_no_respondent_is_left_out_and_named() -> None:
    rows = _many(member, 20, 100, segment="A") + _many(member, 0, 7, segment="B", responded=False)

    performance = _measure(rows)

    assert performance.unrepresented == ("B",)
    assert _shown(_only(performance).all.base_rate).value == pytest.approx(0.2)


def test_a_single_segment_with_one_rate_weighs_like_no_weighting() -> None:
    rows = _many(flagged, 15, 30) + _many(member, 12, 60, rate=0.05)

    weighted = _shown(_only(_measure(rows)).all.lift)
    plain = _shown(_only(_measure(rows, config=UNWEIGHTED)).all.lift)

    assert weighted.value == pytest.approx(plain.value)
    assert (weighted.lower, weighted.upper) == pytest.approx((plain.lower, plain.upper))


def test_recall_is_the_weighted_share_of_irregular_random_checks_the_rule_flagged() -> None:
    rows = _many(member, 8, 10, rule=True) + _many(member, 12, 90) + _many(flagged, 15, 30)

    recall = _shown(_only(_measure(rows)).all.recall)

    assert recall.value == pytest.approx(8 / 20)
    assert (recall.counts[0].events, recall.counts[0].n) == (8, 20)
    assert recall.counts[0].name == "irregular_control_group"


def test_control_group_lift_compares_flagged_random_checks_with_all_of_them() -> None:
    """30 flagged members, 15 irregular; 90 others, 9 irregular. p_F = 0.5, p = 24/120 = 0.2,
    lift 2.5; s = 30/120. The interval is the ratio p_F / p_U = 0.5 / 0.1 mapped through
    RR / (s RR + 1 - s)."""
    rows = _many(member, 15, 30, rule=True) + _many(member, 9, 90)

    figures = _only(_measure(rows, "control_group")).all

    relative = ratio_interval(15, 30, 9, 90, 0.95)

    def mapped(ratio: float) -> float:
        return ratio / (0.25 * ratio + 0.75)

    lift, precision = _shown(figures.lift), _shown(figures.precision)
    assert lift.value == pytest.approx(2.5)
    assert (lift.lower, lift.upper) == pytest.approx(
        (mapped(relative.lower), mapped(relative.upper))
    )
    assert lift.method == "miettinen_nurminen_unflagged"
    assert precision.value == pytest.approx(0.5)
    assert precision.counts[0].name == "flagged_control_group"


def test_a_rule_that_flags_every_irregular_random_check_is_bounded_by_one_over_its_share() -> None:
    rows = _many(member, 12, 30, rule=True) + _many(member, 0, 90)

    lift = _shown(_only(_measure(rows, "control_group")).all.lift)

    assert lift.value == pytest.approx(4.0)
    assert lift.upper == pytest.approx(4.0)
    assert lift.lower < 4.0


def test_a_rule_that_flags_every_random_check_has_a_lift_of_exactly_one() -> None:
    rows = _many(member, 12, 40, rule=True)

    lift = _shown(_only(_measure(rows, "control_group")).all.lift)

    assert (lift.value, lift.lower, lift.upper) == (1.0, 1.0, 1.0)


def test_material_figures_count_only_material_infractions() -> None:
    rows = (
        _many(flagged, 12, 30)
        + _many(flagged, 10, 10, material=False)
        + _many(member, 10, 60)
        + _many(member, 10, 10, material=False)
    )

    by_type = _only(_measure(rows))

    assert _shown(by_type.all.precision).value == pytest.approx(22 / 40)
    assert _shown(by_type.material.precision).value == pytest.approx(12 / 40)
    assert _shown(by_type.material.lift).value == pytest.approx((12 / 40) / (10 / 70))


def test_a_segment_keeps_the_census_flagged_there_and_the_members_drawn_there() -> None:
    rows = (
        _many(flagged, 15, 30, segment="A")
        + _many(flagged, 2, 30, segment="B")
        + _many(member, 10, 50, segment="A")
        + _many(member, 30, 50, segment="B")
    )

    performance = _measure(rows, segment="A")

    figures = _only(performance).all
    assert _shown(figures.precision).value == 0.5
    assert _shown(figures.base_rate).value == pytest.approx(0.2)
    assert performance.flagged == 30
    assert performance.control_group_response.n == 50


def test_another_rules_flags_do_not_count() -> None:
    rows = _many(flagged, 20, 40, key=OTHER) + _many(member, 20, 100)

    performance = _measure(rows)

    assert performance.flagged == 0
    assert _short(_only(performance).all.precision).missing[0].inspections == 30


def test_with_no_data_there_is_no_control_type_and_no_rate() -> None:
    performance = _measure([])

    assert performance.by_control_type == ()
    assert performance.control_group_response.value is None
    assert performance.census_response is not None
    assert performance.census_response.value is None


def test_the_control_group_method_has_no_census() -> None:
    rows = _many(flagged, 20, 40) + _many(member, 20, 100)

    performance = _measure(rows, "control_group")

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
    rows = _many(flagged, 30, 30) + _many(member, 10, 300)

    lift = _shown(_only(_measure(rows)).all.lift)

    assert math.isfinite(lift.upper)
    assert lift.lower < 30.0 < lift.upper


def test_the_worked_example_of_the_documentation() -> None:
    """``docs/statistics.md``, "A worked example": 400 flagged, 380 with a report, 120 irregular,
    of which 31 are random checks; segment A at 5%, 27 irregular of 270 respondents out of 300
    members, 9 of them flagged; segment B at 20%, 38 of 190 out of 200, 22 flagged."""

    def segment(
        name: str, rate: float, irregular: int, responded: int, members: int, hit: int
    ) -> list[DeclarationRow]:
        found = [
            member(number, number < irregular, segment=name, rate=rate, rule=number < hit)
            for number in range(responded)
        ]
        missing = _many(member, 0, members - responded, segment=name, rate=rate, responded=False)
        return found + [replace(row, declaration_id=row.declaration_id + "-x") for row in missing]

    rows = (
        _many(flagged, 120 - 31, 380 - 31)
        + [
            replace(row, report=None, declaration_id=f"F-none-{n}")
            for n, row in enumerate(_many(flagged, 0, 20))
        ]
        + segment("A", 0.05, 27, 270, 300, 9)
        + segment("B", 0.2, 38, 190, 200, 22)
    )

    figures = _only(_measure(rows)).all

    lift, base, recall = _shown(figures.lift), _shown(figures.base_rate), _shown(figures.recall)
    precision = _shown(figures.precision)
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
