"""What the control group can and cannot be a reference for (review of P4).

- Outside the policy's random control type there is no random reference: random checks there are
  the ones something sent to a stricter control.
- A rule version is measured only on the random checks it could have flagged: those with a
  version decided while it was evaluated.
- A random check counts as flagged only if a version up to the one inspected was flagged.
- ``inconclusive`` is non-response, counted apart in every cell.
- A rule that finds nothing in its census is shown, not hidden for want of irregularities.

The populations are the cases of the independent review's probe (``pure_probe.py``), generated
with fixed seeds.
"""

from __future__ import annotations

import random

import pytest

from portorium.statistics.figures import (
    Config,
    Figure,
    Minimum,
    NoRandomReference,
    NotEnough,
    Shown,
)
from portorium.statistics.observed import draw
from portorium.statistics.performance import ControlTypeFigures, FlagPerformance, flag_performance
from portorium.statistics.units import (
    Decided,
    DeclarationRow,
    Evaluated,
    Flag,
    FlagKey,
    Member,
    Report,
    RuleKey,
)

CONFIG = Config(weighting="inverse_rate", confidence=0.95, minimum=Minimum(10, 30))
R, OTHER = RuleKey("R", 1), RuleKey("O", 1)
OLD, NEW = RuleKey("R", 1), RuleKey("R", 2)
EVERYWHERE = Evaluated(rule_sets=frozenset({"RS-1", "RS-2"}))


def _report(irregular: bool, control: str, version: int = 1, result: str | None = None) -> Report:
    found = result or ("irregularity" if irregular else "compliant")
    return Report(version, found, control, material_irregularity=irregular)


def _member(control: str, rule_set: str = "RS-1") -> Member:
    return Member(
        version=1,
        segment="S",
        rate=0.10,
        channel="orange",
        control_type=control,
        random_control_type="documentary",
        decided=(Decided(1, rule_set, 1),),
    )


def _measure(
    rows: list[DeclarationRow], key: FlagKey, evaluated: Evaluated = EVERYWHERE
) -> FlagPerformance:
    drawn = draw(rows, None, CONFIG)
    return flag_performance(rows, drawn, key, "hybrid", evaluated, None, CONFIG)


def _by_type(performance: FlagPerformance) -> dict[str, ControlTypeFigures]:
    return {item.control_type: item for item in performance.by_control_type}


def _shown(figure: Figure) -> Shown:
    assert isinstance(figure, Shown), figure
    return figure


def _physical_population(other_rule: bool) -> list[DeclarationRow]:
    """Probe A: a rule sends 4% to a physical check, 40% irregular; unflagged declarations are 5%
    irregular under the documentary random check; 10% are drawn."""
    draws = random.Random(7)  # noqa: S311 - a reproducible simulation
    rows = []
    for number in range(200_000):
        by_rule = draws.random() < 0.04
        by_other = other_rule and draws.random() < 0.04
        drawn = draws.random() < 0.10
        if not (by_rule or by_other or drawn):
            continue
        probability = 0.40 if by_rule else 0.10 if by_other else 0.05
        control = "physical" if (by_rule or by_other) else "documentary"
        flags: dict[FlagKey, Flag] = {}
        if by_rule:
            flags[R] = Flag(1, "S", "red", "physical")
        if by_other:
            flags[OTHER] = Flag(1, "S", "red", "physical")
        report = _report(draws.random() < probability, control)
        member = _member(control) if drawn else None
        rows.append(DeclarationRow(f"D{number}", member, flags, report))
    return rows


@pytest.mark.parametrize("other_rule", [False, True], ids=["alone", "with-another-rule"])
def test_outside_the_random_control_type_there_is_no_random_reference(other_rule: bool) -> None:
    physical = _by_type(_measure(_physical_population(other_rule), R))["physical"]

    assert _shown(physical.all.precision).value == pytest.approx(0.40, abs=0.02)
    for figures in (physical.all, physical.material_irregularity):
        assert figures.base_rate == NoRandomReference("wilson")
        assert figures.lift == NoRandomReference("miettinen_nurminen")
        assert figures.recall == NoRandomReference("wilson")


def test_within_the_random_control_type_only_checks_drawn_at_it_are_the_reference() -> None:
    rows = _physical_population(other_rule=False)

    documentary = _by_type(_measure(rows, R))["documentary"]

    base = _shown(documentary.all.base_rate)
    assert base.value == pytest.approx(0.05, abs=0.005)
    assert isinstance(documentary.all.precision, NotEnough)


def _late_version_population() -> list[DeclarationRow]:
    """Probe B: one condition flags 10%, 30% irregular against 5%; version 1 is evaluated for
    the first 90% of the period (rule set RS-1), version 2 for the last 10% (RS-2)."""
    draws = random.Random(8)  # noqa: S311 - a reproducible simulation
    rows = []
    for number in range(300_000):
        hit = draws.random() < 0.10
        late = number >= 270_000
        drawn = draws.random() < 0.10
        if not (hit or drawn):
            continue
        key = NEW if late else OLD
        flags: dict[FlagKey, Flag] = {key: Flag(1, "S", "orange", "documentary")} if hit else {}
        member = _member("documentary", "RS-2" if late else "RS-1") if drawn else None
        report = _report(draws.random() < (0.30 if hit else 0.05), "documentary")
        rows.append(DeclarationRow(f"D{number}", member, flags, report))
    return rows


def test_a_version_is_measured_on_the_random_checks_decided_while_it_was_evaluated() -> None:
    rows = _late_version_population()

    old = _by_type(_measure(rows, OLD, Evaluated(rule_sets=frozenset({"RS-1"}))))["documentary"]
    new = _by_type(_measure(rows, NEW, Evaluated(rule_sets=frozenset({"RS-2"}))))["documentary"]

    for figures in (old.all, new.all):
        recall = _shown(figures.recall)
        assert recall.lower <= 0.40 <= recall.upper
        lift = _shown(figures.lift)
        assert lift.lower <= 0.30 / 0.075 <= lift.upper
    assert _shown(new.all.base_rate).counts[0].n < _shown(old.all.base_rate).counts[0].n / 5


def test_a_random_check_flagged_only_after_its_inspection_is_not_flagged() -> None:
    """Probe C: 40 random checks inspected at version 1, which the rule flagged only at
    version 2, afterwards."""
    late_flag: dict[FlagKey, Flag] = {R: Flag(2, "S", "orange", "documentary")}
    rows = [
        DeclarationRow(f"M{n}", _member("documentary"), late_flag, _report(n < 20, "documentary"))
        for n in range(40)
    ] + [
        DeclarationRow(f"U{n}", _member("documentary"), {}, _report(n < 12, "documentary"))
        for n in range(200)
    ]

    performance = _measure(rows, R)

    assert performance.census_response is not None
    assert (performance.census_response.events, performance.census_response.n) == (0, 40)
    assert _shown(_by_type(performance)["documentary"].all.recall).value == 0.0


def test_a_rule_that_finds_nothing_in_its_census_is_shown() -> None:
    flagged = [
        DeclarationRow(
            f"F{n}", None, {R: Flag(1, "S", "orange", "documentary")}, _report(False, "documentary")
        )
        for n in range(500)
    ]
    members = [
        DeclarationRow(f"M{n}", _member("documentary"), {}, _report(n < 50, "documentary"))
        for n in range(400)
    ]

    figures = _by_type(_measure(flagged + members, R))["documentary"].all

    precision, lift = _shown(figures.precision), _shown(figures.lift)
    assert (precision.value, precision.lower) == (0.0, 0.0)
    assert lift.lower == 0.0
    assert lift.upper < 0.1


def test_a_census_below_the_inspection_minimum_is_still_not_enough() -> None:
    flagged = [
        DeclarationRow(
            f"F{n}", None, {R: Flag(1, "S", "orange", "documentary")}, _report(False, "documentary")
        )
        for n in range(29)
    ]

    figures = _by_type(_measure(flagged, R))["documentary"].all

    assert isinstance(figures.precision, NotEnough)
    assert figures.precision.missing[0].irregularities == 0
    assert figures.precision.missing[0].inspections == 1


def test_inconclusive_is_non_response_counted_apart_in_its_cell() -> None:
    key_flag: dict[FlagKey, Flag] = {R: Flag(1, "S", "orange", "documentary")}
    census = [
        DeclarationRow(f"F{n}", None, key_flag, _report(n < 15, "documentary")) for n in range(40)
    ] + [
        DeclarationRow(
            f"I{n}", None, key_flag, _report(False, "documentary", result="inconclusive")
        )
        for n in range(10)
    ]
    members = [
        DeclarationRow(f"M{n}", _member("documentary"), {}, _report(n < 20, "documentary"))
        for n in range(100)
    ] + [
        DeclarationRow(
            f"N{n}",
            _member("documentary"),
            {},
            _report(False, "documentary", result="inconclusive"),
        )
        for n in range(25)
    ]

    performance = _measure(census + members, R)
    precision = _shown(_by_type(performance)["documentary"].all.precision)
    base = _shown(_by_type(performance)["documentary"].all.base_rate)

    assert (precision.counts[0].events, precision.counts[0].n) == (15, 40)
    inconclusive = precision.counts[0].inconclusive
    assert inconclusive is not None
    assert (inconclusive.events, inconclusive.n) == (10, 50)
    assert base.value == pytest.approx(0.20)
    assert performance.control_group_response.events == 100
    assert performance.control_group_response.n == 125
    assert performance.census_response is not None
    assert (performance.census_response.events, performance.census_response.n) == (40, 50)


def _late_response_population(late_response: float) -> list[DeclarationRow]:
    """The re-review's probe G: segments A (20% irregular) and B (4%), both drawn at 10%; a rule
    version evaluated only on the last 3,000 random checks (rule set RS-2), when segment A
    responded at ``late_response`` while everything else responded fully. The truth for the late
    period is 12%."""
    draws = random.Random(1)  # noqa: S311 - a reproducible simulation
    rows = []
    for number in range(30_000):
        late = number >= 27_000
        segment = "A" if draws.random() < 0.5 else "B"
        irregular = draws.random() < (0.20 if segment == "A" else 0.04)
        responded = draws.random() < late_response if late and segment == "A" else True
        member = Member(
            1,
            segment,
            0.10,
            "orange",
            "documentary",
            "documentary",
            (Decided(1, "RS-2" if late else "RS-1", 1),),
        )
        report = _report(irregular, "documentary") if responded else None
        rows.append(DeclarationRow(f"D{number}", member, {}, report))
    return rows


@pytest.mark.parametrize("late_response", [1.0, 0.3])
def test_a_late_version_weighs_its_random_checks_by_the_response_of_its_own_period(
    late_response: float,
) -> None:
    late = Evaluated(rule_sets=frozenset({"RS-2"}))

    performance = _measure(_late_response_population(late_response), NEW, late)

    base = _shown(_by_type(performance)["documentary"].all.base_rate)
    assert base.lower <= 0.12 <= base.upper
    response = performance.control_group_response
    assert response.n == 3000
    assert response.events == sum(
        1 for row in _late_response_population(late_response)[27_000:] if row.report is not None
    )


def test_a_segment_silent_in_a_versions_period_is_unrepresented_for_it() -> None:
    late = Evaluated(rule_sets=frozenset({"RS-2"}))

    performance = _measure(_late_response_population(0.0), NEW, late)

    assert performance.unrepresented == ("A",)
    assert _measure(_late_response_population(0.0), OLD).unrepresented == ()


@pytest.mark.parametrize(
    "evaluated",
    [Evaluated(), Evaluated(rule_sets=frozenset({"RS-9"}))],
    ids=["held-nowhere", "held-elsewhere"],
)
def test_a_random_check_with_no_decided_version_could_be_flagged_by_nothing(
    evaluated: Evaluated,
) -> None:
    undecided = Member(1, "S", 0.10, "orange", "documentary", "documentary", ())
    rows = [
        DeclarationRow(f"U{n}", undecided, {}, _report(n < 12, "documentary")) for n in range(200)
    ]

    performance = _measure(rows, R, evaluated)

    assert (performance.control_group_response.events, performance.control_group_response.n) == (
        0,
        0,
    )


def test_a_rule_that_sends_its_flags_past_the_random_control_type_has_no_recall_there() -> None:
    """A physical rule's flagged random checks are checked physically, never at the documentary
    random check: a recall of 0 there would be structural, not a finding."""
    rows = _physical_population(other_rule=False)
    drawn = draw(rows, None, CONFIG)

    performance = flag_performance(
        rows, drawn, R, "hybrid", EVERYWHERE, None, CONFIG, sent_past=frozenset({"documentary"})
    )

    documentary = _by_type(performance)["documentary"]
    assert documentary.all.recall == NoRandomReference("wilson")
    assert documentary.material_irregularity.recall == NoRandomReference("wilson")
    _shown(documentary.all.base_rate)


def test_only_the_random_control_types_members_were_drawn_at_are_references() -> None:
    rows = [
        DeclarationRow(f"M{n}", _member("documentary"), {}, _report(n < 20, "documentary"))
        for n in range(100)
    ]

    assert draw(rows, None, CONFIG).random_control_types == frozenset({"documentary"})
    assert draw([], None, CONFIG).random_control_types == frozenset()
