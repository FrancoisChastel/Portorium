"""How random checks are inspected compared with targeted inspections: office and network
aggregates, never per officer, and an office only with at least five officers."""

from __future__ import annotations

from dataclasses import replace

import pytest
from statsmodels.stats.proportion import confint_proportions_2indep

from portorium.statistics.figures import Config, Minimum, Missing
from portorium.statistics.means import summarise, t_quantile, welch_difference
from portorium.statistics.quality import MIN_OFFICERS, Comparison, Inspected, quality

CONFIG = Config(weighting="inverse_rate", confidence=0.95, minimum=Minimum(10, 30))
BASE = Inspected(
    office="NBO",
    officer="officer-1",
    random=False,
    waiting_seconds=3600.0,
    active_seconds=1200.0,
    complete=True,
    checklist_share=1.0,
    captured=True,
    direct=False,
)


def _inspections(
    count: int, office: str = "NBO", officers: int = 5, **changes: object
) -> list[Inspected]:
    return [
        replace(BASE, office=office, officer=f"officer-{number % officers}", **changes)  # type: ignore[arg-type]
        for number in range(count)
    ]


def _shown(comparison: Comparison) -> Comparison:
    assert comparison.difference is not None, comparison
    return comparison


def test_shares_are_compared_with_newcombes_interval() -> None:
    random = _inspections(40, random=True)
    random = [replace(item, direct=number < 4) for number, item in enumerate(random)]
    targeted = [replace(item, direct=number < 20) for number, item in enumerate(_inspections(50))]

    network = quality(random + targeted, CONFIG).network

    expected = confint_proportions_2indep(4, 40, 20, 50, compare="diff", method="newcomb")
    direct = _shown(network.direct_openings)
    assert direct.difference is not None
    assert direct.difference.value == pytest.approx(0.1 - 0.4)
    assert (direct.difference.lower, direct.difference.upper) == pytest.approx(expected)
    assert direct.method == "newcombe"
    assert direct.random is not None
    assert (direct.random.value, direct.random.n) == (0.1, 40)
    assert (network.random, network.targeted) == (40, 50)


def test_times_are_compared_with_welchs_interval() -> None:
    random = [
        replace(item, waiting_seconds=float(7200 + 60 * number))
        for number, item in enumerate(_inspections(30, random=True))
    ]
    targeted = [
        replace(item, waiting_seconds=float(3600 + 30 * number))
        for number, item in enumerate(_inspections(40))
    ]

    waiting = _shown(quality(random + targeted, CONFIG).network.waiting_seconds)

    first = summarise([item.waiting_seconds or 0.0 for item in random])
    second = summarise([item.waiting_seconds or 0.0 for item in targeted])
    expected = welch_difference(first, second, 0.95)
    assert waiting.difference == expected
    assert waiting.method == "welch"
    assert waiting.random is not None
    half = t_quantile(0.975, 29) * (first.variance / 30) ** 0.5
    assert (waiting.random.lower, waiting.random.upper) == pytest.approx(
        (first.mean - half, first.mean + half)
    )


def test_a_time_not_measured_is_left_out_of_its_comparison() -> None:
    random = _inspections(30, random=True) + _inspections(5, random=True, waiting_seconds=None)

    waiting = quality(random + _inspections(40), CONFIG).network.waiting_seconds

    assert waiting.random is not None
    assert waiting.random.n == 30


def test_too_few_inspections_in_a_group_give_what_is_missing() -> None:
    comparison = quality(_inspections(12, random=True) + _inspections(40), CONFIG).network.complete

    assert comparison.difference is None
    assert (comparison.random, comparison.targeted) == (None, None)
    assert comparison.missing == (Missing("random", 0, 18),)


def test_an_office_with_fewer_than_five_officers_is_folded_into_the_network() -> None:
    small = _inspections(40, office="MSA", officers=MIN_OFFICERS - 1, random=True) + _inspections(
        40, office="MSA", officers=MIN_OFFICERS - 1
    )
    large = _inspections(40, random=True) + _inspections(40)

    result = quality(small + large, CONFIG)

    assert [(office.office, office.officers) for office in result.offices] == [("NBO", 5)]
    assert result.folded == ("MSA",)
    assert (result.network.random, result.network.targeted) == (80, 80)


def test_officers_are_counted_once_whatever_their_number_of_inspections() -> None:
    rows = _inspections(200, officers=5, random=True) + _inspections(200, officers=5)

    (office,) = quality(rows, CONFIG).offices

    assert office.officers == 5


def test_checklist_coverage_leaves_out_inspections_without_a_checklist() -> None:
    random = _inspections(30, random=True, checklist_share=0.5) + _inspections(
        10, random=True, checklist_share=None
    )
    targeted = _inspections(30, checklist_share=1.0)

    coverage = _shown(quality(random + targeted, CONFIG).network.checklist_coverage)

    assert coverage.random is not None
    assert (coverage.random.value, coverage.random.n) == (0.5, 30)
    assert coverage.difference is not None
    assert coverage.difference.value == pytest.approx(-0.5)


def test_outcome_capture_and_completeness_are_shares_of_inspections() -> None:
    random = _inspections(30, random=True, captured=False) + _inspections(10, random=True)
    targeted = _inspections(30, complete=False) + _inspections(30)

    network = quality(random + targeted, CONFIG).network

    assert network.outcome_captured.random is not None
    assert network.outcome_captured.random.value == pytest.approx(10 / 40)
    assert network.complete.targeted is not None
    assert network.complete.targeted.value == pytest.approx(0.5)


def test_nothing_inspected_gives_nothing_to_compare() -> None:
    result = quality([], CONFIG)

    assert result.offices == ()
    assert result.network.active_seconds.missing == (
        Missing("random", 0, 30),
        Missing("targeted", 0, 30),
    )
