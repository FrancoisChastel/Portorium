"""The control group's summary: per segment and overall, with response rates and an alert where
a segment does not meet the minimum."""

from __future__ import annotations

from typing import Any

import pytest

from portorium.statistics.figures import Config, Figure, Minimum, Missing, Shown
from portorium.statistics.summary import control_group_summary
from portorium.statistics.units import DeclarationRow, Member, Report

CONFIG = Config(weighting="inverse_rate", confidence=0.95, minimum=Minimum(10, 30))


def _members(
    segment: str, irregular: int, total: int, *, rate: float = 0.1, **options: Any
) -> list[DeclarationRow]:
    responded = options.get("responded", True)
    control = options.get("control", "documentary")
    rows = []
    for number in range(total):
        found = number < irregular
        report = Report(1, "irregularity" if found else "compliant", control, found)
        rows.append(
            DeclarationRow(
                f"{segment}-{control}-{responded}-{number}",
                member=Member(1, segment, rate, "orange", "documentary", responded),
                report=report if responded else None,
            )
        )
    return rows


def _shown(figure: Figure) -> Shown:
    assert isinstance(figure, Shown), figure
    return figure


def test_each_segment_has_its_members_rates_response_and_base_rate() -> None:
    rows = _members("A", 10, 40, rate=0.1) + _members("A", 0, 10, rate=0.1, responded=False)

    summary = control_group_summary(rows, CONFIG)

    (segment,) = summary.segments
    assert (segment.segment, segment.rates, segment.group.members) == ("A", (0.1,), 50)
    assert (segment.group.response.events, segment.group.response.n) == (40, 50)
    (documentary,) = segment.group.by_control_type
    assert _shown(documentary.all).value == pytest.approx(0.25)
    assert segment.group.missing == ()


def test_a_segment_below_the_minimum_raises_an_alert_with_what_it_misses() -> None:
    rows = _members("A", 10, 40) + _members("B", 3, 20, rate=0.5)

    summary = control_group_summary(rows, CONFIG)

    alerts = {item.segment: item.group.missing for item in summary.segments}
    assert alerts == {"A": (), "B": (Missing("B", 7, 10),)}


def test_overall_figures_weigh_each_segment_by_its_rate() -> None:
    """A: rate 0.1, 40 respondents, 4 irregular. B: rate 0.5, 40 respondents, 20 irregular.
    Weighted: (4*10 + 20*2) / (40*10 + 40*2) = 80 / 480."""
    rows = _members("A", 4, 40, rate=0.1) + _members("B", 20, 40, rate=0.5)

    overall = control_group_summary(rows, CONFIG).overall

    (documentary,) = overall.by_control_type
    assert _shown(documentary.all).value == pytest.approx(80 / 480)
    assert overall.members == 80


def test_a_segment_that_never_responded_is_unrepresented_and_alerted() -> None:
    rows = _members("A", 10, 40) + _members("B", 0, 5, responded=False)

    summary = control_group_summary(rows, CONFIG)

    assert summary.unrepresented == ("B",)
    assert summary.segments[1].group.by_control_type == ()
    assert summary.segments[1].group.missing == (Missing("B", 10, 30),)


def test_base_rates_are_given_per_control_type_performed() -> None:
    rows = _members("A", 10, 40) + _members("A", 12, 30, control="physical")

    overall = control_group_summary(rows, CONFIG).overall

    rates = {item.control_type: _shown(item.all).value for item in overall.by_control_type}
    assert rates == pytest.approx({"documentary": 0.25, "physical": 0.4})


def test_material_base_rates_count_only_material_infractions() -> None:
    rows = _members("A", 12, 40)
    rows = [
        row
        if row.report is None or int(row.declaration_id.rsplit("-", 1)[1]) < 10
        else DeclarationRow(
            row.declaration_id,
            member=row.member,
            report=Report(1, row.report.result, "documentary", False),
        )
        for row in rows
    ]

    (documentary,) = control_group_summary(rows, CONFIG).overall.by_control_type

    assert _shown(documentary.all).value == pytest.approx(12 / 40)
    assert _shown(documentary.material).value == pytest.approx(10 / 40)


def test_an_empty_control_group_has_no_segment_and_alerts_overall() -> None:
    summary = control_group_summary([], CONFIG)

    assert summary.segments == ()
    assert summary.overall.members == 0
    assert summary.overall.response.value is None
    assert summary.overall.missing == (Missing("overall", 10, 30),)


def test_declarations_outside_the_control_group_are_not_counted() -> None:
    outside = DeclarationRow("X-1", report=Report(1, "irregularity", "documentary", True))

    summary = control_group_summary([outside, *_members("A", 10, 40)], CONFIG)

    assert summary.overall.members == 40
