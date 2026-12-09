"""The bodies of the statistics routes, each with the basis it was computed on."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from portorium.index.amendments import AmendedAfterControl
from portorium.statistics.service import Measured
from portorium.statistics.summary import GroupSummary
from portorium.statistics.units import RuleKey, ThresholdKey
from portorium.statistics.views import (
    Basis,
    FigureOut,
    Frozen,
    MissingOut,
    QualityGroupOut,
    RateOut,
    RulePerformanceOut,
    SettingsOut,
    ThresholdPerformanceOut,
    figure_out,
    missing_out,
    performance_fields,
    rate_out,
)


class RulesOut(Basis):
    segment: str | None
    rules: list[RulePerformanceOut]


class RuleVersionPerformanceOut(Basis):
    segment: str | None
    rule: RulePerformanceOut


class ThresholdsOut(Basis):
    segment: str | None
    thresholds: list[ThresholdPerformanceOut]


class BaseRatesOut(Frozen):
    control_type: str
    all: FigureOut
    material_irregularity: FigureOut


class GroupOut(Frozen):
    members: int
    response: RateOut
    by_control_type: list[BaseRatesOut]
    alert: list[MissingOut]
    """What the group lacks for the minimum; empty when it is met."""


class SegmentOut(GroupOut):
    segment: str
    rates: list[float]


class ControlGroupOut(Basis):
    segment: str | None
    overall: GroupOut
    unrepresented: list[str]
    segments: list[SegmentOut]


class PowerOut(Frozen):
    method: Literal["wilson"] = "wilson"
    confidence: float
    settings: SettingsOut
    base_rate: float
    half_width: float
    inspections: int
    """Random inspections with a usable result."""


class OfficeQualityOut(QualityGroupOut):
    office: str


class RandomQualityOut(Basis):
    month: str
    """The calendar month (UTC) of the first reports compared; ``as_of`` is its end."""
    min_officers: int
    officers: int
    network: QualityGroupOut | None
    """``null`` below ``min_officers`` officers."""
    offices: list[OfficeQualityOut]
    folded_offices: list[str]


class AmendedVersionOut(Frozen):
    version: int
    decided_at: datetime
    channel: str
    segment: str
    selected: bool


class AmendmentOut(Frozen):
    declaration_id: str
    earlier: AmendedVersionOut
    """The first version that received a control channel."""
    later: AmendedVersionOut
    """The latest version decided after it."""


class AmendmentsOut(Basis):
    amendments: list[AmendmentOut]


def rule_out(measured: Measured) -> RulePerformanceOut:
    key = measured.key
    if not isinstance(key, RuleKey):
        raise TypeError("Not a rule version.")
    fields = performance_fields(
        measured.performance, measured.channel, measured.control_type, measured.selectivity
    )
    return RulePerformanceOut.model_validate(
        {"rule_id": key.rule_id, "version": key.version, "title": measured.title, **fields}
    )


def threshold_out(measured: Measured) -> ThresholdPerformanceOut:
    key = measured.key
    if not isinstance(key, ThresholdKey):
        raise TypeError("Not a threshold.")
    fields = performance_fields(
        measured.performance, measured.channel, measured.control_type, measured.selectivity
    )
    return ThresholdPerformanceOut.model_validate(
        {"signal": key.signal, "at_least": key.at_least, **fields}
    )


def group_fields(group: GroupSummary) -> dict[str, object]:
    return {
        "members": group.members,
        "response": rate_out(group.response),
        "by_control_type": [
            BaseRatesOut(
                control_type=item.control_type,
                all=figure_out(item.all),
                material_irregularity=figure_out(item.material_irregularity),
            )
            for item in group.by_control_type
        ],
        "alert": missing_out(group.missing),
    }


def amendment_out(item: AmendedAfterControl) -> AmendmentOut:
    return AmendmentOut(
        declaration_id=item.declaration_id,
        earlier=AmendedVersionOut(
            version=item.earlier_version,
            decided_at=item.earlier_decided_at,
            channel=item.earlier_channel,
            segment=item.earlier_segment,
            selected=item.earlier_selected,
        ),
        later=AmendedVersionOut(
            version=item.later_version,
            decided_at=item.later_decided_at,
            channel=item.later_channel,
            segment=item.later_segment,
            selected=item.later_selected,
        ),
    )
