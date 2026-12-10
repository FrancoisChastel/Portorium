"""How random checks are inspected compared with targeted inspections: office and network
aggregates within each control type, never per officer, and never a figure from which a group of
fewer than five officers can be worked out by subtraction."""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

import pytest
from statsmodels.stats.proportion import confint_proportions_2indep

from portorium.statistics.figures import Config, Minimum, Missing
from portorium.statistics.means import summarise, t_quantile, welch_difference
from portorium.statistics.quality import (
    MIN_OFFICERS,
    Comparison,
    ControlQuality,
    Inspected,
    QualityGroup,
    quality,
)

CONFIG = Config(weighting="inverse_rate", confidence=0.95, minimum=Minimum(10, 30))
BASE = Inspected(
    office="NBO",
    officer="officer-1",
    kind="targeted",
    control_type="documentary",
    waiting_seconds=3600.0,
    active_seconds=1200.0,
    complete=True,
    checklist_share=1.0,
    captured=True,
    direct=False,
)


def _inspections(
    count: int, office: str = "NBO", officers: int = 5, **changes: Any
) -> list[Inspected]:
    return [
        replace(BASE, office=office, officer=f"{office}-{number % officers}", **changes)
        for number in range(count)
    ]


def _random(count: int, **changes: Any) -> list[Inspected]:
    return _inspections(count, kind="random", **changes)


def _network(inspected: list[Inspected]) -> QualityGroup:
    network = quality(inspected, CONFIG).network
    assert network is not None
    return network


def _within(group: QualityGroup, control_type: str = "documentary") -> ControlQuality:
    (found,) = [item for item in group.by_control_type if item.control_type == control_type]
    return found


def _shown(comparison: Comparison) -> Comparison:
    assert comparison.difference is not None, comparison
    return comparison


def test_shares_are_compared_with_newcombes_interval() -> None:
    random_checks = [replace(item, direct=n < 4) for n, item in enumerate(_random(40))]
    targeted = [replace(item, direct=n < 20) for n, item in enumerate(_inspections(50))]

    within = _within(_network(random_checks + targeted))

    expected = confint_proportions_2indep(4, 40, 20, 50, compare="diff", method="newcomb")
    direct = _shown(within.direct_openings)
    assert direct.difference is not None
    assert direct.difference.value == pytest.approx(0.1 - 0.4)
    assert (direct.difference.lower, direct.difference.upper) == pytest.approx(expected)
    assert direct.method == "newcombe"
    assert direct.random is not None
    assert (direct.random.value, direct.random.n) == (0.1, 40)
    assert (within.random, within.targeted) == (40, 50)


def test_times_are_compared_with_welchs_interval() -> None:
    random_checks = [
        replace(item, waiting_seconds=float(7200 + 60 * n)) for n, item in enumerate(_random(30))
    ]
    targeted = [
        replace(item, waiting_seconds=float(3600 + 30 * n))
        for n, item in enumerate(_inspections(40))
    ]

    waiting = _shown(_within(_network(random_checks + targeted)).waiting_seconds)

    first = summarise([item.waiting_seconds or 0.0 for item in random_checks])
    second = summarise([item.waiting_seconds or 0.0 for item in targeted])
    assert waiting.difference == welch_difference(first, second, 0.95)
    assert waiting.method == "welch"
    assert waiting.random is not None
    half = t_quantile(0.975, 29) * (first.variance / 30) ** 0.5
    assert (waiting.random.lower, waiting.random.upper) == pytest.approx(
        (first.mean - half, first.mean + half)
    )


def test_each_control_type_is_compared_apart() -> None:
    inspected = (
        _random(30)
        + _inspections(30)
        + _random(30, control_type="physical", active_seconds=3000.0)
        + _inspections(30, control_type="physical", active_seconds=3000.0)
    )

    network = _network(inspected)

    assert [item.control_type for item in network.by_control_type] == ["documentary", "physical"]
    physical = _shown(_within(network, "physical").active_seconds)
    assert physical.random is not None
    assert physical.random.value == 3000.0


def test_a_time_not_measured_is_left_out_of_its_comparison() -> None:
    inspected = _random(30) + _random(5, waiting_seconds=None) + _inspections(40)

    waiting = _within(_network(inspected)).waiting_seconds

    assert waiting.random is not None
    assert waiting.random.n == 30


def test_too_few_inspections_in_a_group_give_what_is_missing() -> None:
    comparison = _within(_network(_random(12) + _inspections(40))).complete

    assert comparison.difference is None
    assert (comparison.random, comparison.targeted) == (None, None)
    assert comparison.missing == (Missing("random", 0, 18),)


def test_checklist_coverage_leaves_out_inspections_without_a_checklist() -> None:
    inspected = (
        _random(30, checklist_share=0.5)
        + _random(10, checklist_share=None)
        + _inspections(30, checklist_share=1.0)
    )

    coverage = _shown(_within(_network(inspected)).checklist_coverage)

    assert coverage.random is not None
    assert (coverage.random.value, coverage.random.n) == (0.5, 30)
    assert coverage.difference is not None
    assert coverage.difference.value == pytest.approx(-0.5)


def test_outcome_capture_and_completeness_are_shares_of_inspections() -> None:
    inspected = (
        _random(30, captured=False)
        + _random(10)
        + _inspections(30, complete=False)
        + _inspections(30)
    )

    within = _within(_network(inspected))

    assert within.outcome_captured.random is not None
    assert within.outcome_captured.random.value == pytest.approx(10 / 40)
    assert within.complete.targeted is not None
    assert within.complete.targeted.value == pytest.approx(0.5)


def _subtraction_probe() -> list[Inspected]:
    """The review's probe E: offices of 6, 7 and 1 officers, 80 inspections each, half random;
    the lone officer of SMALL works random checks in 300 seconds, everyone else in 900."""
    draws = random.Random(10)  # noqa: S311 - a reproducible simulation
    inspected = []
    for office, officers in (("BIG1", 6), ("BIG2", 7), ("SMALL", 1)):
        for officer in range(officers):
            for number in range(80):
                checked = number % 2 == 0
                seconds = (300.0 if office == "SMALL" and checked else 900.0) + draws.random()
                inspected.append(
                    replace(
                        BASE,
                        office=office,
                        officer=f"{office}-{officer}",
                        kind="random" if checked else "targeted",
                        active_seconds=seconds,
                    )
                )
    return inspected


def test_no_group_of_fewer_than_five_officers_can_be_worked_out_by_subtraction() -> None:
    inspected = _subtraction_probe()

    result = quality(inspected, CONFIG)

    assert [office.office for office in result.offices] == ["BIG2"]
    assert result.folded == ("BIG1", "SMALL")
    assert result.network is not None
    network = _within(result.network).active_seconds.random
    (shown,) = [_within(office.figures).active_seconds.random for office in result.offices]
    assert network is not None
    assert shown is not None
    rest = (network.value * network.n - shown.value * shown.n) / (network.n - shown.n)
    lone = [
        item.active_seconds
        for item in inspected
        if item.office == "SMALL" and item.kind == "random"
    ]
    assert abs(rest - sum(lone) / len(lone)) > 100
    folded_officers = {item.officer for item in inspected if item.office in result.folded}
    assert len(folded_officers) >= MIN_OFFICERS


def test_the_network_needs_five_officers_too() -> None:
    result = quality(_random(40, officers=4) + _inspections(40, officers=4), CONFIG)

    assert result.network is None
    assert result.offices == ()
    assert result.officers == 4


def test_an_office_with_fewer_than_five_officers_is_folded_into_the_network() -> None:
    small = _inspections(40, office="MSA", officers=2)
    large = _random(40) + _inspections(40)
    other = _inspections(40, office="KSM", officers=5)

    result = quality(small + large + other, CONFIG)

    assert [(office.office, office.figures.officers) for office in result.offices] == [("NBO", 5)]
    assert result.folded == ("KSM", "MSA")
    assert result.network is not None
    assert result.network.officers == 12


def test_officers_are_counted_once_whatever_their_number_of_inspections() -> None:
    (office,) = quality(_random(200) + _inspections(200), CONFIG).offices

    assert office.figures.officers == 5


def test_nothing_inspected_gives_nothing_to_compare() -> None:
    result = quality([], CONFIG)

    assert (result.network, result.offices, result.folded, result.officers) == (None, (), (), 0)


def _check(office: str, officer: str, checked: bool, seconds: float, control: str) -> Inspected:
    return replace(
        BASE,
        office=office,
        officer=officer,
        kind="random" if checked else "targeted",
        control_type=control,
        active_seconds=seconds,
    )


def _offices(offices: dict[str, int], control: str = "documentary") -> list[Inspected]:
    """80 checks per officer, half random, at ``control``."""
    return [
        _check(office, f"{office}-{officer}", number % 2 == 0, 900.0, control)
        for office, officers in offices.items()
        for officer in range(officers)
        for number in range(80)
    ]


def _cell(group: QualityGroup | None, control_type: str) -> ControlQuality | None:
    if group is None:
        return None
    found = [item for item in group.by_control_type if item.control_type == control_type]
    return found[0] if found else None


def test_a_control_type_one_officer_works_alone_is_withheld_in_the_office_and_the_network() -> None:
    """The re-review's probe F: offices of 6 officers, where only A-0 performs physical checks."""
    inspected = _offices({"A": 6, "B": 6}) + [
        _check("A", "A-0", number % 2 == 0, 200.0 if number % 2 == 0 else 950.0, "physical")
        for number in range(80)
    ]

    result = quality(inspected, CONFIG)

    office_a = next(item.figures for item in result.offices if item.office == "A")
    for physical in (_cell(office_a, "physical"), _cell(result.network, "physical")):
        assert physical is not None
        assert (physical.random, physical.targeted) == (None, None)
        assert physical.active_seconds.random is None
        assert physical.active_seconds.withheld == ("random", "targeted")
    documentary = _cell(office_a, "documentary")
    assert documentary is not None
    assert documentary.active_seconds.withheld == ()


def test_a_folded_offices_lone_officer_is_not_shown_in_the_network_row() -> None:
    """Probe F2: the only physical checks are D-0's, D being folded into the network."""
    inspected = _offices({"A": 6, "B": 6, "C": 3, "D": 2}) + [
        _check("D", "D-0", number % 2 == 0, 222.0, "physical") for number in range(80)
    ]

    result = quality(inspected, CONFIG)

    physical = _cell(result.network, "physical")
    assert physical is not None
    assert physical.active_seconds.random is None
    assert physical.active_seconds.withheld == ("random", "targeted")


def test_cells_of_a_control_type_are_folded_until_the_rest_has_five_officers() -> None:
    """Three offices of 6 officers; at physical, A and B have 5 officers each and C 2. C's physical
    cell is withheld, and so must be one of A's and B's, or the network minus them gives C's."""
    inspected = _offices({"A": 6, "B": 6, "C": 6})
    for office, officers in (("A", 5), ("B", 5), ("C", 2)):
        inspected += [
            _check(office, f"{office}-{officer}", number % 2 == 0, 600.0, "physical")
            for officer in range(officers)
            for number in range(40)
        ]

    result = quality(inspected, CONFIG)

    shown = [
        item.office
        for item in result.offices
        if (cell := _cell(item.figures, "physical")) is not None
        and cell.active_seconds.withheld == ()
    ]
    assert len(shown) == 1
    rest = {
        item.officer
        for item in inspected
        if item.control_type == "physical" and item.office not in shown
    }
    assert len(rest) >= MIN_OFFICERS
    network = _cell(result.network, "physical")
    assert network is not None
    assert network.active_seconds.withheld == ()


def test_a_measure_only_one_officers_reports_carry_is_withheld() -> None:
    """The final review's probe: two offices of 6 officers, where only A-0's reports carry a
    waiting time and a checklist. Those two measures would be A-0's own; the others stand."""
    inspected = [
        replace(
            check,
            waiting_seconds=50.0 + number if check.officer == "A-0" else None,
            checklist_share=(0.2 if number % 2 == 0 else 0.9) if check.officer == "A-0" else None,
        )
        for number, check in enumerate(_offices({"A": 6, "B": 6}))
    ]

    result = quality(inspected, CONFIG)

    office_a = next(item.figures for item in result.offices if item.office == "A")
    for group in (office_a, result.network):
        documentary = _cell(group, "documentary")
        assert documentary is not None
        assert documentary.waiting_seconds.withheld == ("random", "targeted")
        assert documentary.checklist_coverage.withheld == ("random", "targeted")
        assert documentary.checklist_coverage.random is None
        assert documentary.active_seconds.withheld == ()
        assert documentary.random is not None


def test_a_measure_is_folded_until_the_rest_of_its_contributors_has_five_officers() -> None:
    """Three offices of 6 officers; checklists come from 5 officers at A and at B and 2 at C. C's
    checklist figure is withheld, and so must be A's or B's."""
    contributors = {"A": 5, "B": 5, "C": 2}
    inspected = [
        replace(
            check,
            checklist_share=1.0
            if int(check.officer.split("-")[1]) < contributors[check.office]
            else None,
        )
        for check in _offices({"A": 6, "B": 6, "C": 6})
    ]

    result = quality(inspected, CONFIG)

    shown = [
        item.office
        for item in result.offices
        if (cell := _cell(item.figures, "documentary")) is not None
        and cell.checklist_coverage.withheld == ()
    ]
    assert len(shown) == 1
    rest = {
        item.officer
        for item in inspected
        if item.checklist_share is not None and item.office not in shown
    }
    assert len(rest) >= MIN_OFFICERS
    assert {item.office for item in result.offices} == {"A", "B", "C"}
