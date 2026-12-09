"""Rows built by hand for the tests of the pure statistics.

``flagged`` makes a declaration the rule flagged and that was inspected outside the control
group; ``member`` a random check, drawn under a policy whose random control type is documentary
and decided under the rule set that holds the rule. ``measure`` weighs the control group and
measures the rule, as the service does.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from portorium.statistics.figures import Config, Figure, Minimum, NotEnough, Shown
from portorium.statistics.observed import draw
from portorium.statistics.performance import (
    ControlTypeFigures,
    FlagPerformance,
    Method,
    flag_performance,
)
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

RULE = RuleKey("R-1", 1)
OTHER = RuleKey("R-2", 1)
CONFIG = Config(weighting="inverse_rate", confidence=0.95, minimum=Minimum(10, 30))
UNWEIGHTED = replace(CONFIG, weighting="unweighted")
RULE_SET = "RS-1"
EVERYWHERE = Evaluated(rule_sets=frozenset({RULE_SET}))
RANDOM_TYPES = frozenset({"documentary"})


def report(
    irregular: bool,
    control: str = "documentary",
    result: str | None = None,
    material: bool | None = None,
) -> Report:
    return Report(
        version=1,
        result=result or ("irregularity" if irregular else "compliant"),
        control_performed=control,
        material_irregularity=irregular if material is None else material,
    )


def flagged(
    number: int, irregular: bool, *, segment: str = "S", key: RuleKey = RULE, **found: Any
) -> DeclarationRow:
    flag = Flag(version=1, segment=segment, channel="orange", control_type="documentary")
    return DeclarationRow(f"F-{number}", flags={key: flag}, report=report(irregular, **found))


def member(
    number: int,
    irregular: bool,
    *,
    segment: str = "S",
    rate: float = 0.1,
    responded: bool = True,
    rule: bool = False,
    **found: Any,
) -> DeclarationRow:
    drawn = Member(
        version=1,
        segment=segment,
        rate=rate,
        channel="orange",
        control_type="documentary",
        random_control_type="documentary",
        decided=(Decided(1, RULE_SET, 1),),
    )
    flags: dict[FlagKey, Flag] = {RULE: Flag(1, segment, "orange", "documentary")} if rule else {}
    outcome = report(irregular, **found) if responded else None
    return DeclarationRow(f"M-{segment}-{number}", member=drawn, flags=flags, report=outcome)


def many(
    make: Callable[..., DeclarationRow], irregular: int, total: int, **options: Any
) -> list[DeclarationRow]:
    return [make(number, number < irregular, **options) for number in range(total)]


def only(performance: FlagPerformance) -> ControlTypeFigures:
    (single,) = performance.by_control_type
    return single


def shown(figure: Figure) -> Shown:
    assert isinstance(figure, Shown), figure
    return figure


def short(figure: Figure) -> NotEnough:
    assert isinstance(figure, NotEnough), figure
    return figure


def measure(
    rows: list[DeclarationRow],
    method: Method = "hybrid",
    segment: str | None = None,
    config: Config = CONFIG,
) -> FlagPerformance:
    drawn = draw(rows, segment, config, RANDOM_TYPES)
    return flag_performance(rows, drawn, RULE, method, EVERYWHERE, segment, config)
